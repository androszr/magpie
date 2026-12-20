"""Ask the knowledge base a question, or write a digest: retrieval, reading, checking, rendering.

Ordinary code picks the notes and passages, numbers them, checks every source number the answer
names against the numbers it issued and writes the links. The Mac's Claude only reads the numbered
material and words the answer: no tools, no folder, an empty working folder, reached through
`magpie.claude` alone. Nothing here touches the network or starts a program of its own.
"""
from __future__ import annotations

import re
import sqlite3
import tempfile
import time
from datetime import date
from pathlib import Path
from typing import Any, Dict, List, NamedTuple, Optional, Tuple

from magpie import kb as kb_mod, kb_db, kb_index, prompts, search as search_mod
from magpie import topics as topics_mod
from magpie import stopwords, textfold, toolpath
from magpie.analytics import track
from magpie.claude import ClaudeError, SubprocessClaude, extract_json

# ---------------------------------------------------------------- limits

MAX_TERMS = 12
ASK_NOTES = 10
ASK_PASSAGES = 20
PASSAGES_PER_NOTE = 3
ASK_BUDGET = 60000
DIGEST_NOTES = 40
DIGEST_BUDGET = 80000
MIN_CUT = 500
MAX_QUESTION = 2000
MAX_PARAGRAPH = 1200
MAX_NOT_COVERED = 8
NOT_COVERED_CHARS = 300
ASK_PARAGRAPHS = 8
DIGEST_PARAGRAPHS = 12
CLAUDE_TIMEOUT = 300
FACT_BONUS = 2.0
CANDIDATES = 30
MARKERS = ("<<<QUESTION_START>>>", "<<<QUESTION_END>>>", "<<<SOURCES_START>>>", "<<<SOURCES_END>>>")

MESSAGES = {
    "nothing_retrieved": "The notes hold nothing that matches that.",
    "claude_failed": "Claude could not be reached or did not answer.",
    "claude_limit": "Claude's usage limit is reached; try again after it resets.",
    "invalid_output": "Claude's answer could not be read, even after a second try.",
    "nothing_cited": "No statement in the answer could be tied to a note.",
}

_BLOCKS = re.compile(r"^<!-- magpie:([a-z]+):start.*?^<!-- magpie:\1:end[^\n]*\n?", re.S | re.M)
_MARKER_LINES = re.compile(r"^<!-- /?magpie:[^\n]*-->\s*$", re.M)
_DETAILS = re.compile(r"^## Source details\b.*?(?=^## |\Z)", re.S | re.M)
_IMAGE_LINK = re.compile(r"!?\[([^\]]*)\]\([^)]*\)")
_URL = re.compile(r"(?:https?://|ftp://|file://|mailto:|xmpp:|www\.)\S+", re.I)
_DATA_URI = re.compile(r"\bdata:[^\s]*", re.I)
_RELATIVE_URL = re.compile(r"(?<![:\w])//[^\s/]\S*")


_CONTROL = re.compile("[\x00-\x08\x0b-\x1f\x7f-\x9f]")


def escape_html(text: str) -> str:
    """No raw HTML or entity-encoded scheme can survive: & < > become entities."""
    return str(text).replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")


class AskError(Exception):
    def __init__(self, reason: str, message: str = "", not_covered=None, uncited=None, warnings=None):
        Exception.__init__(self, reason)
        self.reason = reason
        self.message = message or MESSAGES.get(reason, reason)
        self.not_covered = list(not_covered or [])
        self.uncited = list(uncited or [])
        self.warnings = list(warnings or [])


class Source(NamedTuple):
    n: int
    title: str
    date: str
    kind: str
    label: str
    rel_path: str
    text: str


class Paragraph(NamedTuple):
    text: str
    sources: List[int]


class Answer(NamedTuple):
    paragraphs: List[Paragraph]
    uncited: List[str]
    not_covered: List[str]
    dropped: int


class Outcome(NamedTuple):
    ok: bool
    mode: str
    markdown: str
    paragraphs: List[Paragraph]
    sources: List[Source]
    not_covered: List[str]
    uncited: List[str]
    saved_path: Optional[str]
    warnings: List[str]
    error: Optional[str]
    message: str
    abs_paths: Dict[int, str]


# ---------------------------------------------------------------- question terms

def question_terms(question: str) -> List[str]:
    stop = stopwords.EN | stopwords.PL
    out: List[str] = []
    for w in textfold.terms(question):
        if len(w) < 3 or w in stop or w in out:
            continue
        out.append(w)
        if len(out) >= MAX_TERMS:
            break
    return out


# ---------------------------------------------------------------- reading one note

def _clean_body(text: str) -> str:
    _, body = kb_index.split_front_matter(text)
    body = _BLOCKS.sub("", body)
    body = _DETAILS.sub("", body)
    body = _MARKER_LINES.sub("", body)
    return re.sub(r"\n{3,}", "\n\n", body).strip()


def _read(path: Path) -> str:
    try:
        return path.read_text(encoding="utf-8", errors="replace")
    except OSError:
        return ""


def _section(body: str, heading: str) -> str:
    lines = body.split("\n")
    out: List[str] = []
    inside = False
    for line in lines:
        if line.startswith("## "):
            if inside:
                break
            inside = line[3:].strip().lower().startswith(heading.lower())
            continue
        if inside:
            out.append(line)
    return "\n".join(out).strip()


def _cut_to_fit(text: str, room: int) -> Optional[str]:
    if len(text) <= room:
        return text
    if room < MIN_CUT:
        return None
    window = text[:room]
    brk = window.rfind("\n\n")
    return (window[:brk] if brk >= MIN_CUT // 2 else window).rstrip()


def _fill(candidates: List[Source], budget: int) -> Tuple[List[Source], bool]:
    """Number the candidates in order while they fit the budget; (sources, anything left out)."""
    out: List[Source] = []
    used = 0
    left_out = False
    for c in candidates:
        got = _cut_to_fit(c.text, budget - used)
        if got is None or not got.strip():
            left_out = True
            continue
        if got != c.text:
            left_out = True
        used += len(got)
        out.append(c._replace(n=len(out) + 1, text=got))
    return out, left_out


# ---------------------------------------------------------------- retrieval

def _note_source(kb: Path, rel: str, title: str, day: str, kind: str, text: str = "") -> Source:
    return Source(0, title, day, kind, "", rel, text or _clean_body(_read(kb / rel)))


def _retrieve_fts(kb: Path, terms: List[str], question: str) -> List[Source]:
    conn = kb_db.open_index(kb)
    try:
        kb_db.refresh(kb, conn)
        strict = list(terms)
        loose = [kb_db.loose_prefix(w) for w in terms if len(w) >= 5]
        scored: Dict[int, float] = dict(kb_db.search_notes(conn, strict, loose, CANDIDATES))
        despaced = "".join(textfold.terms(question))
        bonus = set()
        for nid, key in conn.execute("SELECT note_id, key FROM note_facts"):
            if len(key) >= 3 and key in despaced:
                bonus.add(nid)
        for nid in bonus:
            scored[nid] = scored.get(nid, 0.0) + FACT_BONUS
        info = {}
        for nid in scored:
            row = conn.execute("SELECT rel_path, title, ingested, kind FROM notes WHERE id=?",
                               (nid,)).fetchone()
            if row:
                info[nid] = row
        ranked = sorted((n for n in scored if n in info),
                        key=lambda n: (-scored[n], info[n][0]))[:ASK_NOTES]
        notes = [_note_source(kb, info[n][0], info[n][1], info[n][2], info[n][3]) for n in ranked]
        passages: List[Source] = []
        per_note: Dict[int, int] = {}
        for _cid, nid, label, text, _s in kb_db.search_chunks(conn, strict, loose, ASK_PASSAGES * 6):
            if per_note.get(nid, 0) >= PASSAGES_PER_NOTE:
                continue
            row = info.get(nid) or conn.execute(
                "SELECT rel_path, title, ingested, kind FROM notes WHERE id=?", (nid,)).fetchone()
            if not row:
                continue
            per_note[nid] = per_note.get(nid, 0) + 1
            passages.append(Source(0, row[1], row[2], row[3], label or "", row[0], text))
            if len(passages) >= ASK_PASSAGES:
                break
        return notes + passages
    finally:
        conn.close()


def _retrieve_scan(kb: Path, terms: List[str]) -> List[Source]:
    best: Dict[str, Tuple[int, int, Any]] = {}
    for term in terms:
        report = search_mod.find(kb, [term], {}, ASK_NOTES * 3)
        for pos, h in enumerate(report.hits):
            if Path(h.path).name.endswith((".source.md", ".transcript.md")):
                continue
            count, bestpos, hit = best.get(h.path, (0, pos, h))
            best[h.path] = (count + 1, min(bestpos, pos), hit)
    ordered = sorted(best.items(), key=lambda kv: (-kv[1][0], kv[1][1], kv[0]))[:ASK_NOTES]
    out: List[Source] = []
    root = kb.resolve()
    for path, (_c, _p, hit) in ordered:
        try:
            rel = str(Path(path).resolve().relative_to(root))
        except ValueError:
            continue
        out.append(_note_source(kb, rel, hit.title, hit.ingested, hit.kind))
    return out


def retrieve(kb_dir, question: str) -> Tuple[List[Source], str, List[str]]:
    """(numbered sources, backend, warnings). Raises AskError('nothing_retrieved')."""
    kb = Path(str(kb_dir)).expanduser()
    terms = question_terms(question)
    if not terms:
        raise AskError("nothing_retrieved")
    warnings: List[str] = []
    try:
        candidates = _retrieve_fts(kb, terms, question)
        backend = "fts"
    except (kb_db.IndexUnavailable, sqlite3.Error):
        candidates = _retrieve_scan(kb, terms)
        backend = "scan"
        warnings.append("passages_unavailable")
    candidates = [c for c in candidates if c.rel_path and _allowed(c.rel_path)]
    sources, _cut = _fill(candidates, ASK_BUDGET)
    if not sources:
        raise AskError("nothing_retrieved", warnings=warnings)
    return sources, backend, warnings


def _allowed(rel: str) -> bool:
    first = rel.split("/", 1)[0]
    return first not in ("answers", "topics", "entities", "archive") and rel != "index.md"


# ---------------------------------------------------------------- digest selection

def digest_sources(kb_dir, *, topic: Optional[str], since: Optional[str], baseline: bool
                   ) -> Tuple[List[Source], str, List[str]]:
    kb = Path(str(kb_dir)).expanduser()
    warnings: List[str] = []
    candidates: List[Source] = []
    if baseline:
        page = kb / "baseline.md"
        if not page.is_file():
            raise AskError("nothing_retrieved",
                           "The page Where we are today does not exist yet: file the baseline video first.")
        meta = kb_index.read_note(page)
        candidates.append(Source(0, meta.title or "Where we are today", "", "baseline", "",
                                 "baseline.md", _clean_body(_read(page))))
    backend, metas = search_mod.library(kb)
    filters = search_mod.clean_filters({"topic": topic, "since": since})
    picked = []
    for m in metas:
        if not _allowed(m.rel_path) or m.rel_path.endswith((".source.md", ".transcript.md")):
            continue
        if not search_mod.matches(m, filters):
            continue
        if baseline and m.baseline not in ("new", "extends", "contradicts"):
            continue
        picked.append(m)
    picked.sort(key=lambda m: m.rel_path)
    picked.sort(key=lambda m: m.ingested, reverse=True)
    if len(picked) > DIGEST_NOTES:
        warnings.append("digest_cut")
    for m in picked[:DIGEST_NOTES]:
        body = _clean_body(_read(kb / m.rel_path))
        parts = []
        if m.summary:
            parts.append(m.summary)
        why = _section(body, "Why it matters")
        if why:
            parts.append("Why it matters: " + why)
        points = _section(body, "Key points")
        if points:
            parts.append("Key points:\n" + points)
        candidates.append(Source(0, m.title, m.ingested, m.kind, "", m.rel_path, "\n\n".join(parts)))
    if len(candidates) - (1 if baseline else 0) < 1:
        raise AskError("nothing_retrieved", warnings=warnings)
    sources, cut = _fill(candidates, DIGEST_BUDGET)
    if cut and "digest_cut" not in warnings:
        warnings.append("digest_cut")
    if not sources:
        raise AskError("nothing_retrieved", warnings=warnings)
    if baseline and sources[0].rel_path != "baseline.md":
        # the prompt tells Claude source 1 is the baseline page: never hand it a note instead
        raise AskError("nothing_retrieved", "The page Where we are today is empty: file the baseline "
                       "video again.", warnings=warnings)
    return sources, backend, warnings


# ---------------------------------------------------------------- prompt

def _strip_markers(text: str) -> str:
    text = str(text)
    while True:
        new = text
        for m in MARKERS:
            new = new.replace(m, "")
        if new == text:
            return text
        text = new


def _header(s: Source) -> str:
    bits = [b for b in (s.date, s.kind, s.label) if b]
    return "[%d] %s (%s)" % (s.n, _strip_markers(s.title), ", ".join(_strip_markers(b) for b in bits))


def build_prompt(instructions: str, question: str, sources: List[Source], retry_reason: str = "") -> str:
    parts = [topics_mod.mission_for(topics_mod.active()).rstrip(), instructions.rstrip(),
             "<<<QUESTION_START>>>\n%s\n<<<QUESTION_END>>>" % _strip_markers(question).strip()]
    body = ["<<<SOURCES_START>>>"]
    for s in sources:
        body.append("%s\n%s\n" % (_header(s), _strip_markers(s.text)))
    body.append("<<<SOURCES_END>>>")
    parts.append("\n".join(body))
    if retry_reason:
        parts.append("Your previous answer was not valid: %s; reply with the JSON object only." % retry_reason)
    return "\n\n".join(parts) + "\n"


# ---------------------------------------------------------------- validation

def clean_text(text: str) -> str:
    text = _CONTROL.sub("", str(text))
    text = _IMAGE_LINK.sub(lambda m: m.group(1), text)
    text = _URL.sub("", text)
    text = _DATA_URI.sub("", text)
    text = _RELATIVE_URL.sub("", text)
    text = text.replace("](", " ")
    text = escape_html(text).replace("[", "(").replace("]", ")")  # no link or definition syntax
    return re.sub(r"\s+", " ", text).strip()


def validate(obj: Any, issued, *, max_paragraphs: int = ASK_PARAGRAPHS, min_sources: int = 1) -> Answer:
    """The Answer, or ValueError(reason) when nothing usable is in obj."""
    issued = set(issued)
    if not isinstance(obj, dict):
        raise ValueError("the answer is not a JSON object")
    raw = obj.get("paragraphs")
    if isinstance(raw, dict):
        raw = [raw]
    if not isinstance(raw, list):
        raise ValueError("`paragraphs` must be a list")
    cited: List[Paragraph] = []
    uncited: List[str] = []
    dropped = 0
    usable = 0
    for item in raw[:max_paragraphs]:
        if not isinstance(item, dict) or not isinstance(item.get("text"), str):
            continue
        text = clean_text(item["text"])[:MAX_PARAGRAPH].strip()
        if not text:
            continue
        usable += 1
        nums = set()
        rawsrc = item.get("sources")
        for x in rawsrc if isinstance(rawsrc, list) else []:
            if isinstance(x, int) and not isinstance(x, bool) and x in issued:
                nums.add(x)
            else:
                dropped += 1
        if len(nums) >= min_sources:
            cited.append(Paragraph(text, sorted(nums)))
        else:
            uncited.append(text)
    if not usable:
        raise ValueError("no paragraph with a `text` string")
    covered: List[str] = []
    rawnc = obj.get("not_covered")
    for x in rawnc if isinstance(rawnc, list) else []:
        if isinstance(x, str) and x.strip():
            covered.append(re.sub(r"\s+", " ", clean_text(x))[:NOT_COVERED_CHARS])
        if len(covered) >= MAX_NOT_COVERED:
            break
    covered = [c for c in covered if c]
    return Answer(cited, uncited, covered, dropped)


# ---------------------------------------------------------------- the Claude call

def _ask_claude(claude, instructions: str, question: str, sources: List[Source], *,
                max_paragraphs: int, min_sources: int, warnings: List[str]) -> Answer:
    issued = [s.n for s in sources]
    reason = ""
    for attempt in (0, 1):
        prompt = build_prompt(instructions, question, sources, reason)
        with tempfile.TemporaryDirectory(prefix="magpie-claude-") as cwd:
            try:
                res = claude.run(prompt, timeout=CLAUDE_TIMEOUT, cwd=cwd, no_tools=True)
            except ClaudeError as e:
                raise AskError("claude_limit" if e.reason == "limit" else "claude_failed", warnings=warnings)
        try:
            answer = validate(extract_json(res.text), issued, max_paragraphs=max_paragraphs,
                              min_sources=min_sources)
            break
        except ClaudeError:
            reason = "unreadable JSON"
        except ValueError as e:
            reason = str(e)
        if attempt == 0:
            warnings.append("claude_retried")
    else:
        raise AskError("invalid_output", warnings=warnings)
    if answer.dropped:
        warnings.append("citation_dropped")
    if not answer.paragraphs:
        raise AskError("nothing_cited", not_covered=answer.not_covered, uncited=answer.uncited,
                       warnings=warnings)
    return answer


# ---------------------------------------------------------------- rendering

def _title(text: str) -> str:
    text = _CONTROL.sub("", str(text)).replace("\\", "\\\\")
    text = escape_html(text).replace("[", "(").replace("]", ")")
    return re.sub(r"\s+", " ", text).strip()


def _link(target: str) -> str:
    return "<%s>" % target if re.search(r"[\s()<>]", target) else target


def render(answer: Answer, sources: List[Source], link_for) -> Tuple[str, List[Source]]:
    """(Markdown, the sources actually cited). link_for(source) gives each link target."""
    by_n = {s.n: s for s in sources}
    lines: List[str] = []
    cited_numbers: List[int] = []
    for p in answer.paragraphs:
        lines.append("%s %s" % (p.text, "".join("[%d]" % n for n in p.sources)))
        lines.append("")
        for n in p.sources:
            if n not in cited_numbers:
                cited_numbers.append(n)
    if answer.not_covered:
        lines.append("**Not covered by the notes:**")
        lines += ["- %s" % x for x in answer.not_covered]
        lines.append("")
    if answer.uncited:
        lines.append("**Not backed by a note:**")
        lines += ["- %s" % x for x in answer.uncited]
        lines.append("")
    cited = [by_n[n] for n in sorted(cited_numbers) if n in by_n]
    lines.append("## Sources")
    lines.append("")
    for s in cited:
        line = "%d. [%s](%s)" % (s.n, _title(s.title), _link(link_for(s)))
        if s.label:
            line += " — %s" % _title(s.label)
        lines.append(line)
    return "\n".join(lines).rstrip() + "\n", cited


# ---------------------------------------------------------------- saving

def _save(kb: Path, title: str, slug: str, mode: str, today: date, answer: Answer,
          sources: List[Source]) -> str:
    folder = kb / "answers"
    folder.mkdir(parents=True, exist_ok=True)
    markdown, _ = render(answer, sources, lambda s: "../" + s.rel_path)
    text = "\n".join(["---", "title: %s" % kb_mod._q(title), 'kind: "answer"',
                      "asked: %s" % kb_mod._q(today.isoformat()), "mode: %s" % kb_mod._q(mode),
                      "---", "", "# %s" % _title(title), "", markdown])
    base = "%s-%s" % (today.isoformat(), kb_mod.slugify(slug))
    return str(kb_mod._write_exclusive(folder, base, 1, text))


# ---------------------------------------------------------------- the two entry points

def _failed(mode: str, e: AskError, extra_warnings: List[str]) -> Outcome:
    warnings = list(extra_warnings) + [w for w in e.warnings if w not in extra_warnings]
    return Outcome(False, mode, "", [], [], e.not_covered, e.uncited, None, warnings,
                   e.reason, e.message, {})


def _run(kb_dir, mode: str, digest_mode: str, question: str, instructions: str, select, *,
         claude, locate, save: bool, title: str, slug: str, today: Optional[date], as_json: bool,
         max_paragraphs: int, min_sources: int, pre_warnings: List[str]) -> Outcome:
    started = time.time()
    kb = Path(str(kb_dir)).expanduser()
    warnings = list(pre_warnings)
    backend = "fts"
    sources: List[Source] = []
    try:
        sources, backend, more = select()
        warnings += more
        if claude is None:
            claude = SubprocessClaude(executable=(locate or toolpath.find_tool)("claude") or "claude")
        answer = _ask_claude(claude, instructions, question, sources, max_paragraphs=max_paragraphs,
                             min_sources=min_sources, warnings=warnings)
    except AskError as e:
        track("kb_ask_failed", {"mode": mode, "reason": e.reason,
                                "duration_ms": int((time.time() - started) * 1000)})
        return _failed(mode, e, warnings)
    root = kb.resolve()
    markdown, cited = render(answer, sources, lambda s: str(root / s.rel_path))
    saved: Optional[str] = None
    if save:
        try:
            saved = _save(kb, title[:120], slug, mode, today or date.today(), answer, sources)
        except OSError:
            warnings.append("answer_not_saved")
    track("kb_asked", {
        "mode": mode, "digest_mode": digest_mode, "sources_sent": len(sources),
        "sources_cited": len(cited), "paragraphs_count": len(answer.paragraphs),
        "uncited_count": len(answer.uncited), "not_covered_count": len(answer.not_covered),
        "citations_dropped": answer.dropped, "retried": "claude_retried" in warnings,
        "saved": saved is not None, "backend": backend,
        "duration_ms": int((time.time() - started) * 1000), "json": bool(as_json),
        "base_builtin": topics_mod.active().builtin})
    return Outcome(True, mode, markdown, answer.paragraphs, cited, answer.not_covered, answer.uncited,
                   saved, warnings, None, "", {s.n: str(root / s.rel_path) for s in cited})


def ask(kb_dir, question: str, *, claude=None, locate=None, save: bool = False,
        as_json: bool = False, today: Optional[date] = None) -> Outcome:
    question = re.sub(r"\s+", " ", question or "").strip()
    pre: List[str] = []
    if len(question) > MAX_QUESTION:
        question = question[:MAX_QUESTION]
        pre.append("question_cut")
    return _run(kb_dir, "ask", "none", question, prompts.load("ask.md"),
                lambda: retrieve(kb_dir, question), claude=claude, locate=locate, save=save,
                title=question, slug=question, today=today, as_json=as_json,
                max_paragraphs=ASK_PARAGRAPHS, min_sources=1, pre_warnings=pre)


MODE_TEXT = {
    "summary": "Sum up what these notes say, grouped by theme, newest developments first.",
    "baseline": ("Source 1 is the page Where we are today; the other sources are notes that add to it, "
                 "extend it or contradict it. Say what has changed against where we are today."),
    "disagreements": ("List statements where two notes disagree. Every such paragraph must cite both "
                      "notes. If no two notes disagree, give one paragraph saying which notes you compared, citing "
                      "them, and say in not_covered that no disagreement was found."),
}


def digest(kb_dir, *, topic: Optional[str] = None, since: Optional[str] = None,
           baseline: bool = False, disagreements: bool = False, claude=None, locate=None,
           save: bool = False, as_json: bool = False, today: Optional[date] = None) -> Outcome:
    mode_key = "baseline" if baseline else "disagreements" if disagreements else "summary"
    desc_bits = ["Digest (%s)" % mode_key]
    if topic:
        desc_bits.append("topic %s" % topic)
    if since:
        desc_bits.append("since %s" % since)
    description = ", ".join(desc_bits)
    instructions = prompts.load("digest.md").replace("@@MODE@@", MODE_TEXT[mode_key])
    slug = "digest-%s-%s" % (mode_key, topic or since or "all")
    return _run(kb_dir, "digest", mode_key, description, instructions,
                lambda: digest_sources(kb_dir, topic=topic, since=since, baseline=baseline),
                claude=claude, locate=locate, save=save, title=description, slug=slug,
                today=today, as_json=as_json, max_paragraphs=DIGEST_PARAGRAPHS,
                min_sources=2 if disagreements else 1, pre_warnings=[])


# ---------------------------------------------------------------- the JSON object

def to_json_object(o: Outcome) -> Dict[str, Any]:
    return {
        "event": "answer",
        "status": "ok" if o.ok else "failed",
        "mode": o.mode,
        "answer_markdown": o.markdown,
        "paragraphs": [{"text": p.text, "sources": list(p.sources)} for p in o.paragraphs],
        "sources": [{"n": s.n, "title": escape_html(s.title), "path": o.abs_paths.get(s.n, ""),
                     "label": _title(s.label) if s.label else None} for s in o.sources],
        "not_covered": list(o.not_covered),
        "uncited": list(o.uncited),
        "saved_path": o.saved_path,
        "warnings": list(o.warnings),
        "error": o.error,
    }
