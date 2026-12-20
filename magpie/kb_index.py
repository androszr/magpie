"""Front page, topic pages and note topic links, rebuilt from the notes themselves.

Ordinary code only: no AI, no network, no outside program. Magpie rewrites
nothing but the marker-delimited blocks; everything outside them is the
person's and kept byte for byte.
"""
from __future__ import annotations

import errno
import fcntl
import os
import re
import tempfile
import json
import time
from pathlib import Path
from typing import Dict, List, NamedTuple, Optional, Tuple
from urllib.parse import quote

from magpie import mdsafe
from magpie.analytics import track
from magpie import topics as topics_mod

INDEX_LATEST = 20
SUMMARY_MAX = 200
LOCK_SECONDS = 10.0
LOCK_NAME = ".magpie.lock"

INDEX_MISSION = (
    "A new AI stack for a retail corporation: start on Claude, then move to open-source\n"
    "models for predictable invoices and shorter lead times.\n"
    "Raise the capabilities of technical and business staff alike.\n"
    "Automation first: AI only where plain automation cannot do the job."
)


def index_mission() -> str:
    """The front page's purpose paragraph: AI Corporate's fixed text, else the base's about."""
    p = topics_mod.active()
    if p.builtin:
        return INDEX_MISSION
    return " ".join(p.about.split()) or "Notes about %s." % p.name

_TAIL = " — Magpie rewrites this block; write your own text above or below it -->"
_LEGACY_TOPICS_LINE = re.compile(r"^\*\*Topics:\*\* (\[[^\]]*\]\(\.\./topics/[a-z0-9-]+\.md\)(, )?)+\s*$")


class KbLockTimeout(Exception):
    pass


class NoteMeta(NamedTuple):
    title: str
    source: str
    kind: str
    ingested: str
    topics: List[str]
    summary: str
    rel_path: str
    warnings: List[str]
    vendors: List[str] = []
    models: List[str] = []
    tools: List[str] = []
    tags: List[str] = []
    baseline: str = ""
    channel: str = ""
    duration_seconds: int = 0


class RebuildReport(NamedTuple):
    notes: int
    changed: List[str]
    warnings: List[str]
    index: Optional[Dict[str, object]] = None


# ---------------------------------------------------------------- reading

def _unquote(v: str) -> str:
    v = v.strip()
    if len(v) >= 2 and v[0] == v[-1] == '"':
        import json
        try:
            return json.loads(v)
        except ValueError:
            return v[1:-1]
    if len(v) >= 2 and v[0] == v[-1] == "'":
        return v[1:-1].replace("''", "'")
    return v


def _split_flow(v: str) -> List[str]:
    inner = v.strip()[1:-1]
    out, cur, quote_ch = [], "", ""
    escaped = False
    for ch in inner:
        if quote_ch:
            cur += ch
            if escaped:
                escaped = False
            elif ch == "\\" and quote_ch == '"':
                escaped = True
            elif ch == quote_ch:
                quote_ch = ""
        elif ch in "\"'":
            quote_ch = ch
            cur += ch
        elif ch == ",":
            out.append(cur)
            cur = ""
        else:
            cur += ch
    out.append(cur)
    return [_unquote(x) for x in out if x.strip()]


def split_front_matter(text: str) -> Tuple[Dict[str, object], str]:
    """(front matter keys, body). A missing or broken header gives ({}, text)."""
    lines = text.split("\n")
    if not lines or lines[0].strip() != "---":
        return {}, text
    end = None
    for i in range(1, len(lines)):
        if lines[i].strip() == "---":
            end = i
            break
    if end is None:
        return {}, text
    fm: Dict[str, object] = {}
    key = None
    for line in lines[1:end]:
        m = re.match(r"^([A-Za-z_][\w-]*):\s*(.*)$", line)
        if m:
            key, val = m.group(1), m.group(2).strip()
            if val.startswith("[") and val.endswith("]"):
                fm[key] = _split_flow(val)
            elif val == "":
                fm[key] = []
            else:
                fm[key] = _unquote(val)
        elif key is not None and re.match(r"^\s*-\s+", line) and isinstance(fm.get(key), list):
            fm[key].append(_unquote(re.sub(r"^\s*-\s+", "", line)))  # type: ignore[union-attr]
    return fm, "\n".join(lines[end + 1:])


def _section_first_line(body: str, heading: str) -> str:
    lines = body.split("\n")
    for i, line in enumerate(lines):
        if line.strip() == heading:
            for nxt in lines[i + 1:]:
                if nxt.startswith("#"):
                    return ""
                if nxt.strip():
                    return nxt.strip()
    return ""


def _one_line(text: str, limit: int = SUMMARY_MAX) -> str:
    text = " ".join(text.split())
    if len(text) <= limit:
        return text
    cut = text[:limit]
    if " " in cut:
        cut = cut[:cut.rfind(" ")]
    return cut.rstrip(" ,;:.") + "…"


def _channel(fm: Dict[str, object]) -> str:
    raw = fm.get("channel")
    if isinstance(raw, str) and raw.strip() and raw.strip().casefold() != "unknown":
        return raw.strip()
    return ""


def _duration_seconds(fm: Dict[str, object]) -> int:
    raw = fm.get("duration_seconds")
    if isinstance(raw, str) and raw.strip().isdigit() and raw.strip().isascii():
        return int(raw.strip())
    text = fm.get("duration")
    if not isinstance(text, str):
        return 0
    parts = text.strip().split(":")
    if len(parts) not in (2, 3) or not all(p.isascii() and p.isdigit() for p in parts):
        return 0
    nums = [int(p) for p in parts]
    if any(n >= 60 for n in nums[1:]):
        return 0
    total = 0
    for n in nums:
        total = total * 60 + n
    return total


def read_note(path) -> NoteMeta:
    p = Path(path)
    warnings: List[str] = []
    try:
        text = p.read_text(encoding="utf-8", errors="replace")
    except OSError:
        text = ""
    fm, body = split_front_matter(text)
    stem = p.stem
    m = re.match(r"^(\d{4}-\d{2}-\d{2})-(.*)$", stem)
    date_part = m.group(1) if m else ""
    title = fm.get("title")
    if not isinstance(title, str) or not title.strip():
        title = (m.group(2) if m else stem).replace("-", " ")
    ingested = fm.get("ingested")
    if not isinstance(ingested, str) or not ingested.strip():
        ingested = date_part
    topics: List[str] = []
    raw = fm.get("topics")
    if isinstance(raw, str):
        raw = [raw]
    allowed = topics_mod.active().slugs
    for t in raw if isinstance(raw, list) else []:
        if t in allowed:
            if t not in topics:
                topics.append(t)
        else:
            warnings.append("unknown_topic:%s" % t)
    summary = fm.get("summary")
    if not isinstance(summary, str) or not summary.strip():
        summary = _section_first_line(body, "## Summary")
    source = fm.get("source") if isinstance(fm.get("source"), str) else ""
    kind = fm.get("kind") if isinstance(fm.get("kind"), str) else ""
    def flat(key: str) -> List[str]:
        raw = fm.get(key)
        if isinstance(raw, str):
            raw = [raw]
        return [x for x in raw if isinstance(x, str) and x.strip()] if isinstance(raw, list) else []

    relation = fm.get("baseline")
    return NoteMeta(title=title, source=source, kind=kind, ingested=ingested, topics=topics,
                    summary=_one_line(summary), rel_path="notes/%s" % p.name, warnings=warnings,
                    vendors=flat("vendors"), models=flat("models"), tools=flat("tools"),
                    tags=flat("tags"), baseline=relation if isinstance(relation, str) else "",
                    channel=_channel(fm), duration_seconds=_duration_seconds(fm))


def list_notes(kb_dir) -> List[NoteMeta]:
    folder = Path(kb_dir) / "notes"
    if not folder.is_dir():
        return []
    notes = [read_note(p) for p in folder.glob("*.md")
             if p.is_file() and not p.name.endswith((".transcript.md", ".source.md"))]
    return sorted(notes, key=lambda n: (n.ingested, n.rel_path), reverse=True)


# ---------------------------------------------------------------- splicing

def _marker_re(name: str, which: str) -> "re.Pattern[str]":
    return re.compile(r"^<!-- magpie:%s:%s" % (re.escape(name), which))


# Marker lines: "<!-- magpie:{name}:start ..." and "<!-- magpie:{name}:end -->"
# ("generated" on index and topic pages, "topics" in notes).
def splice_block(existing_text: Optional[str], block_body: str, name: str,
                 title: str) -> Optional[str]:
    """The page text with its generated block set to block_body, or None if the
    markers are broken (the caller leaves the file alone)."""
    start = "<!-- magpie:%s:start%s" % (name, _TAIL)
    end = "<!-- magpie:%s:end -->" % name
    block = "%s\n%s\n%s\n" % (start, block_body.strip("\n"), end)
    if existing_text is None:
        return "# %s\n\n%s" % (mdsafe.escape(title), block)
    lines = existing_text.split("\n")
    starts = [i for i, l in enumerate(lines) if _marker_re(name, "start").match(l)]
    ends = [i for i, l in enumerate(lines) if _marker_re(name, "end").match(l)]
    if not starts and not ends:
        base = existing_text
        if name == "topics":
            base = "\n".join(l for l in lines if not _LEGACY_TOPICS_LINE.match(l))
            base = re.sub(r"\n{3,}", "\n\n", base)
        if base and not base.endswith("\n"):
            base += "\n"
        return base + ("\n" if base else "") + block
    if len(starts) != 1 or len(ends) != 1 or ends[0] < starts[0]:
        return None
    s, e = starts[0], ends[0]
    new = lines[:s + 1] + block_body.strip("\n").split("\n") + lines[e:]
    return "\n".join(new)


# ---------------------------------------------------------------- rendering

def _link(label: str, target: str) -> str:
    return "[%s](%s)" % (mdsafe.escape(label), quote(target, safe="/"))


def _note_line(n: NoteMeta, prefix: str) -> str:
    file = n.rel_path.split("/", 1)[1]
    parts = [n.ingested] if n.ingested else []
    parts.append(_link(n.title, prefix + "notes/" + file))
    if n.summary:
        parts.append(mdsafe.escape(n.summary))
    return "- " + " — ".join(parts)


def render_index(notes: List[NoteMeta], baseline_exists: bool, entities_exist: bool = False) -> str:
    out = ["## Where we are today", ""]
    out.append("- [Where we are today](baseline.md)" if baseline_exists
               else "- Where we are today — *not yet written*")
    out += ["", "## What this knowledge base is for", "", index_mission(), "", "## Topics", ""]
    for t in topics_mod.active().topics:
        count = sum(1 for n in notes if t.slug in n.topics)
        out.append("- %s — %d note%s" % (_link(t.name, "topics/%s.md" % t.slug), count,
                                         "" if count == 1 else "s"))
    if entities_exist:
        out.append("- %s" % _link("All vendors, models and tools", "entities.md"))
    out += ["", "## Latest notes", ""]
    if notes:
        out += [_note_line(n, "") for n in notes[:INDEX_LATEST]]
    else:
        out.append("_No notes yet._")
    return "\n".join(out)


def render_topic(topic, notes: List[NoteMeta]) -> str:
    mine = [n for n in notes if topic.slug in n.topics]
    out = [topic.description, "", "%d note%s" % (len(mine), "" if len(mine) == 1 else "s"), ""]
    if mine:
        out += [_note_line(n, "../") for n in mine]
    else:
        out.append("_No notes yet._")
    out += ["", "[Back to the index](../index.md)"]
    return "\n".join(out)


def render_note_topics_block(topics) -> str:
    wanted = [t for t in topics_mod.active().topics if t.slug in set(topics)]
    out = ["## Topics", ""]
    if wanted:
        out += ["- [%s](../topics/%s.md)" % (mdsafe.escape(t.name), t.slug) for t in wanted]
    else:
        out.append("_No topics._")
    return "\n".join(out)


# ---------------------------------------------------------------- writing

def write_if_changed(path: Path, text: str) -> bool:
    data = text.encode("utf-8")
    try:
        if path.read_bytes() == data:
            return False
    except OSError:
        pass
    try:
        mode = path.stat().st_mode & 0o7777
    except OSError:
        mode = 0o644
    fd, tmp = tempfile.mkstemp(dir=str(path.parent), prefix=".magpie-", suffix=".tmp")
    try:
        with os.fdopen(fd, "wb") as fh:
            fh.write(data)
        os.chmod(tmp, mode)
        os.replace(tmp, str(path))
    except BaseException:
        try:
            os.unlink(tmp)
        except OSError:
            pass
        raise
    return True


class _Unreadable(Exception):
    pass


def _read(path: Path) -> Optional[str]:
    try:
        return path.read_text(encoding="utf-8")
    except FileNotFoundError:
        return None
    except UnicodeDecodeError:
        raise _Unreadable(str(path))


class _Lock:
    def __init__(self, path: Path, seconds: float):
        self.path, self.seconds, self.fh = path, seconds, None

    def __enter__(self):
        self.fh = open(str(self.path), "a")
        deadline = time.monotonic() + self.seconds
        while True:
            try:
                fcntl.flock(self.fh.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
                return self
            except OSError as e:
                if e.errno not in (errno.EAGAIN, errno.EACCES):
                    self.fh.close()
                    raise
                if time.monotonic() >= deadline:
                    self.fh.close()
                    raise KbLockTimeout(str(self.path))
                time.sleep(0.05)

    def __exit__(self, *exc):
        try:
            fcntl.flock(self.fh.fileno(), fcntl.LOCK_UN)
        finally:
            self.fh.close()


def _put_block(path: Path, body: str, name: str, title: str, rel: str,
               changed: List[str], warnings: List[str]) -> None:
    try:
        existing = _read(path)
    except _Unreadable:
        warnings.append("unreadable:%s" % rel)
        return
    new = splice_block(existing, body, name, title)
    if new is None:
        warnings.append("markers_broken:%s" % rel)
        return
    if write_if_changed(path, new):
        changed.append(rel)


ENTITY_KINDS = (("vendor", "Vendor", "Vendors"), ("model", "Model", "Models"),
                ("tool", "Tool", "Tools"))
RELATED_MAX = 8


def _entity_groups(notes: List[NoteMeta]):
    """{kind: {key: (display name, [notes newest first])}} from the notes' own facts."""
    from magpie import entities
    out = {}
    for kind, _, _ in ENTITY_KINDS:
        names: Dict[str, Dict[str, int]] = {}
        members: Dict[str, List[NoteMeta]] = {}
        for n in notes:
            seen = set()
            for name in getattr(n, kind + "s"):
                key = entities.entity_key(name)
                if not key or key in seen:
                    continue
                seen.add(key)
                names.setdefault(key, {})[name] = names.setdefault(key, {}).get(name, 0) + 1
                members.setdefault(key, []).append(n)
        out[kind] = {k: (sorted(v.items(), key=lambda kv: (-kv[1], kv[0]))[0][0], members[k])
                     for k, v in names.items()}
    return out


def _entity_files(kind: str, groups) -> Dict[str, str]:
    """{key: file name}: a slug per fact, a numeric suffix only when two facts share one."""
    from magpie import kb
    used: Dict[str, int] = {}
    files: Dict[str, str] = {}
    for key in sorted(groups):
        slug = kb.slugify(groups[key][0])
        if slug == "untitled":
            slug = key[:40] or "untitled"
        base = "%s-%s" % (kind, slug)
        used[base] = used.get(base, 0) + 1
        files[key] = "%s.md" % (base if used[base] == 1 else "%s-%d" % (base, used[base]))
    return files


def render_entity(label: str, members: List[NoteMeta]) -> str:
    out = [label, "", "%d note%s" % (len(members), "" if len(members) == 1 else "s"), ""]
    out += [_note_line(n, "../") for n in members]
    out += ["", "[All vendors, models and tools](../entities.md)"]
    return "\n".join(out)


def render_entities(groups, files, existing) -> str:
    out: List[str] = []
    for kind, _, plural in ENTITY_KINDS:
        out += ["## %s" % plural, ""]
        rows = sorted(groups[kind].items(), key=lambda kv: (-len(kv[1][1]), kv[1][0].casefold()))
        if not rows:
            out.append("_None yet._")
        for key, (name, members) in rows:
            count = "%d note%s" % (len(members), "" if len(members) == 1 else "s")
            if files[kind][key] in existing:
                out.append("- %s — %s" % (_link(name, "entities/" + files[kind][key]), count))
            else:
                out.append("- %s — %s" % (mdsafe.escape(name), count))
        out.append("")
    return "\n".join(out).rstrip("\n")


def render_related_block(items) -> str:
    out = ["## Related notes", ""]
    if not items:
        out.append("_None yet._")
    for r in items:
        file = r.path.split("/", 1)[1] if "/" in r.path else r.path
        bits = ["possible duplicate"] if r.duplicate else []
        if r.names:
            bits.append("shares " + ", ".join(mdsafe.escape(x) for x in r.names))
        line = "- " + _link(r.title, file)
        out.append(line + (" — " + " — ".join(bits) if bits else ""))
    return "\n".join(out)


def _put_related(path: Path, body: str, title: str, rel: str,
                 changed: List[str], warnings: List[str]) -> None:
    """Like _put_block, but a first block lands right after the topics block."""
    try:
        existing = _read(path)
    except _Unreadable:
        warnings.append("unreadable:%s" % rel)
        return
    new = None
    if existing is not None:
        lines = existing.split("\n")
        has_related = any(_marker_re("related", "start").match(l) or _marker_re("related", "end").match(l)
                          for l in lines)
        ends = [i for i, l in enumerate(lines) if _marker_re("topics", "end").match(l)]
        starts = [i for i, l in enumerate(lines) if _marker_re("topics", "start").match(l)]
        if not has_related and len(ends) == 1 and len(starts) == 1 and starts[0] < ends[0]:
            block = splice_block(None, body, "related", title)
            block_lines = block[block.index("<!-- magpie:related:start"):].rstrip("\n").split("\n")
            new = "\n".join(lines[:ends[0] + 1] + [""] + block_lines + lines[ends[0] + 1:])
    if new is None:
        new = splice_block(existing, body, "related", title)
    if new is None:
        warnings.append("markers_broken:%s" % rel)
        return
    if write_if_changed(path, new):
        changed.append(rel)


def _refresh_index(kb: Path, notes: List[NoteMeta], full: bool, changed: List[str],
                   warnings: List[str]):
    """Index, entity pages and related blocks. Never raises: trouble is a warning."""
    from magpie import kb_db, related as related_mod
    import sqlite3
    try:
        conn = kb_db.open_index(kb)
    except kb_db.IndexUnavailable:
        warnings.append("search_index_not_updated")
        return None
    try:
        rep = kb_db.rebuild_all(kb, conn) if full else kb_db.refresh(kb, conn)
        groups = _entity_groups(notes)
        files = {kind: _entity_files(kind, groups[kind]) for kind, _, _ in ENTITY_KINDS}
        edir = kb / "entities"
        existing = set(os.listdir(str(edir))) if edir.is_dir() else set()
        for kind, label, _ in ENTITY_KINDS:
            for key, (name, members) in groups[kind].items():
                file = files[kind][key]
                if len(members) >= 2 or file in existing:
                    edir.mkdir(exist_ok=True)
                    _put_block(kb / "entities" / file, render_entity(label, members), "generated",
                               name, "entities/" + file, changed, warnings)
                    existing.add(file)
        # a page whose fact no note carries any more keeps the person's text but lists nobody,
        # so it never links to a note that is gone
        produced = {f for kind_files in files.values() for f in kind_files.values()}
        for file in sorted(existing - produced):
            label = next((lb for kind, lb, _ in ENTITY_KINDS if file.startswith(kind + "-")), None)
            page = edir / file
            try:
                owned = label and page.is_file() and "<!-- magpie:generated:start" in page.read_text(
                    encoding="utf-8", errors="replace")
            except OSError:
                owned = False
            if owned:
                _put_block(page, render_entity(label, []), "generated", label,
                           "entities/" + file, changed, warnings)
        _put_block(kb / "entities.md", render_entities(groups, files, existing), "generated",
                   "Vendors, models and tools", "entities.md", changed, warnings)
        touched = False
        for n in notes:
            items = related_mod.related(conn, n.rel_path, RELATED_MAX)
            before = len(changed)
            _put_related(kb / n.rel_path, render_related_block(items), n.title, n.rel_path,
                         changed, warnings)
            touched = touched or len(changed) > before
        if touched:
            rep2 = kb_db.refresh(kb, conn)  # the new blocks are not indexed; only sizes and times move
            rep = rep._replace(chunks=rep2.chunks)
        return {"backend": "fts", "notes": rep.notes, "chunks": rep.chunks}
    except (kb_db.IndexUnavailable, sqlite3.Error):
        warnings.append("search_index_not_updated")
        return None
    finally:
        conn.close()


def rebuild(kb_dir, full: bool = False) -> RebuildReport:
    kb = Path(kb_dir)
    (kb / "notes").mkdir(parents=True, exist_ok=True)
    (kb / "topics").mkdir(parents=True, exist_ok=True)
    changed: List[str] = []
    warnings: List[str] = []
    with _Lock(kb / LOCK_NAME, LOCK_SECONDS):
        notes = list_notes(kb)
        for n in notes:
            warnings += n.warnings
        for n in notes:
            _put_block(kb / n.rel_path, render_note_topics_block(n.topics), "topics",
                       n.title, n.rel_path, changed, warnings)
        for t in topics_mod.active().topics:
            _put_block(kb / "topics" / ("%s.md" % t.slug), render_topic(t, notes),
                       "generated", t.name, "topics/%s.md" % t.slug, changed, warnings)
        index_info = _refresh_index(kb, notes, full, changed, warnings)
        _put_block(kb / "index.md",
                   render_index(notes, (kb / "baseline.md").is_file(), (kb / "entities.md").is_file()),
                   "generated", "Magpie knowledge base", "index.md", changed, warnings)
    if index_info is None:
        index_info = {"backend": "scan", "notes": len(notes), "chunks": 0}
    return RebuildReport(len(notes), changed, warnings, index_info)


# ---------------------------------------------------------------- tracked entry points

def _bucket(n: int) -> str:
    return "0" if n == 0 else "1-9" if n < 10 else "10-49" if n < 50 else "50+"


def rebuild_tracked(kb_dir, trigger: str, full: bool = False) -> RebuildReport:
    """rebuild(), recording the anonymous counts. Raises what rebuild raises."""
    started = time.time()
    try:
        report = rebuild(kb_dir, True) if full else rebuild(kb_dir)
    except KbLockTimeout:
        track("kb_reindex_failed", {"trigger": trigger, "reason": "lock_timeout"})
        raise
    except (OSError, ValueError):
        track("kb_reindex_failed", {"trigger": trigger, "reason": "write_error"})
        raise
    if any(w.startswith(("markers_broken:", "unreadable:")) for w in report.warnings):
        track("kb_reindex_failed", {"trigger": trigger, "reason": "markers_broken"})
    else:
        track("kb_reindexed", {"trigger": trigger, "notes_bucket": _bucket(report.notes),
                               "changed_count": len(report.changed),
                               "duration_ms": int((time.time() - started) * 1000)})
    return report


def run_reindex(kb_dir, trigger: str, as_json: bool, stdout, stderr, full: bool = False) -> int:
    try:
        report = rebuild_tracked(kb_dir, trigger, full)
    except (KbLockTimeout, OSError, ValueError) as e:
        code = "lock_timeout" if isinstance(e, KbLockTimeout) else "write_error"
        if as_json and stdout is not None:
            stdout.write(json.dumps({"error": code}) + "\n")
        stderr.write("error: could not rebuild the pages (%s)\n" % code)
        return 1
    if as_json and stdout is not None:
        stdout.write(json.dumps({"notes": report.notes, "changed": report.changed,
                                 "warnings": report.warnings, "index": report.index}, ensure_ascii=False) + "\n")
    elif stdout is not None:
        stdout.write("Rebuilt index and %d topic pages from %d notes (%d files changed)\n"
                     % (len(topics_mod.active().topics), report.notes, len(report.changed)))
    for w in report.warnings:
        stderr.write("warning: %s\n" % w)
    return 0
