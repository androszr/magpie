"""The baseline role: one video becomes the knowledge base's "Where we are today" page.

Code prepares the material (the normal video pass: one transcription, key frames),
files the film as an ordinary note, asks Claude one question about the current state,
validates the answer against the material and writes the page. A claim without a real
moment or frame behind it never reaches the page.
"""
from __future__ import annotations

import json
import os
import re
import shutil
import tempfile
import time
from datetime import date, datetime
from pathlib import Path
from typing import Any, Dict, List, NamedTuple, Optional, Tuple

from magpie import kb_index, mdsafe, prompts
from magpie import frames as frames_mod
from magpie import video as video_mod
from magpie.analytics import track
from magpie.claude import ClaudeError, SubprocessClaude
from magpie.progress import Result
from magpie import topics as topics_mod
from magpie import toolpath
from magpie import transcribe as tr
from magpie import understand as understand_mod

KIND = "video"
CLAUDE_TIMEOUT = 1800
MAX_TRANSCRIPT_CHARS = 250_000
MIN_CLAIMS = 5
TIME_SLACK_SECONDS = 1.0

# (json key, heading, empty-section text lives in EMPTY)
SECTION_KEYS = (
    ("team_today", "What the team does now"),
    ("tools_and_models", "Tools and models in use"),
    ("automation_today", "How work is automated today"),
    ("costs_and_invoices", "Costs and invoices"),
    ("skills_technical", "Staff skills: technical"),
    ("skills_business", "Staff skills: business"),
    ("pain_points", "Pain points"),
    ("opportunities", "Opportunities"),
)
BASELINE_SECTIONS = (
    "# Where we are today",
    "## In one paragraph",
    ) + tuple("## " + h for _, h in SECTION_KEYS) + (
    "## Open questions",
    "## Sources",
)
EMPTY = "- Nothing in the source speaks to this yet."

_TIME = re.compile(r"^(?:(\d+):)?(\d{1,2}):(\d{2})$")


class BaselineInvalid(Exception):
    pass


class Material(NamedTuple):
    segments: List[Any]      # tr.Segment-like: start, end, text
    frames: List[Tuple[str, float]]   # (file name, seconds)
    frames_dir: str
    duration: float
    slides: Tuple = ()       # understand.SlideEntry per picture that was written down
    blank: Tuple = ()        # pictures with no text on screen
    record: bool = False     # a slide record was made (the Mac's counts even with no entries)


def material_from_prepared(p) -> Material:
    """Every frame with its written slide record; without a record, at most LOOK_FRAMES
    pictures that Claude opens itself."""
    slides = tuple(getattr(p, "slides", ()) or ())
    record = bool(slides) or getattr(p, "slide_reader", "") == "ocr"
    frames = p.frames if record else frames_mod.look_frames(p.frames)
    blank = tuple(getattr(p, "slides_blank", ()) or ())
    return Material(list(p.segments), [(f.name, f.t) for f in frames], p.frames_dir, p.duration, slides,
                    blank, record)


# ------------------------------------------------------------------ prompt

def build_prompt(material: Material, mission_text: str, error: str = "") -> str:
    transcript = tr.render_transcript(list(material.segments))
    note = ""
    if len(transcript) > MAX_TRANSCRIPT_CHARS:
        cut = transcript[:MAX_TRANSCRIPT_CHARS]
        transcript = cut[:cut.rfind("\n")] if "\n" in cut else cut
        note = "\n(transcript cut here: it was longer)"
    slugs = topics_mod.active().slugs
    topics = "\n".join("  - %s" % t for t in slugs)
    hours = material.duration >= 3600
    by_name = {e.frame: e for e in material.slides}
    blank = set(material.blank)
    has_record = bool(material.slides) or material.record
    frame_lines, size = [], 0
    if material.frames and not has_record:
        frame_lines.append("  (no slide record was made: open each file below with the Read tool to see it)")
        frame_lines += ["  - %s at %s  %s/%s" % (n, tr.fmt_time(t, hours), material.frames_dir.rstrip("/"), n)
                        for n, t in material.frames]
    for n, t in (material.frames if has_record else ()):
        e = by_name.get(n)
        if e is None:
            what = "no text on screen" if n in blank else "not read"
        elif size > understand_mod.SLIDE_RECORD_MAX_CHARS:
            what = "see the transcript page"
        else:
            what = understand_mod.defang_markers(e.title + (": " + e.text if e.text and e.title else e.text))
        line = "  - %s at %s \u2014 %s" % (n, tr.fmt_time(t, hours), what)
        size += len(line) + 1
        frame_lines.append(line)
    frames = "\n".join(frame_lines) or "  (no frames)"
    count = topics_mod.count_word(len(slugs))
    out = (mission_text.rstrip() + "\n\nThe %s topic slugs:\n" % count + topics + "\n\n"
           + prompts.load("baseline.md").replace("@@COUNT@@", count).rstrip()
           + "\n\nVideo length: %s\n\n%s\n%s\n\n"
           % (tr.fmt_time(material.duration, hours),
              "The key frames, each looked at and written down (file name, time, what is on it):"
              if has_record or not material.frames else
              "The key frames you may Read (file name, time, full path):", frames)
           + "<<<TRANSCRIPT_START>>>\n" + (transcript or "(no spoken words)") + note
           + "\n<<<TRANSCRIPT_END>>>\n")
    if error:
        out += "\nYour previous answer was not valid: %s. Reply with the JSON object only.\n" % error
    return out


# ------------------------------------------------------------ parse/validate

def parse_baseline(raw: str) -> Dict[str, Any]:
    """A raw JSON object, or exactly one fenced json block and nothing around it."""
    text = (raw or "").strip()
    m = re.match(r"^```(?:json)?[ \t]*\n(.*)\n```$", text, re.S)
    if m:
        text = m.group(1).strip()
    try:
        obj = json.loads(text)
    except ValueError:
        raise BaselineInvalid("the answer is not a single JSON object")
    if not isinstance(obj, dict):
        raise BaselineInvalid("the answer is not a JSON object")
    return obj


def parse_at(value: Any) -> Optional[float]:
    m = _TIME.match(value.strip()) if isinstance(value, str) else None
    if not m:
        return None
    h, mi, s = int(m.group(1) or 0), int(m.group(2)), int(m.group(3))
    if s > 59 or (m.group(1) and mi > 59):
        return None
    return float(h * 3600 + mi * 60 + s)


def _clean(text: Any) -> str:
    return " ".join(str(text).split())


def validate_baseline(obj: Dict[str, Any], material: Material):
    """(baseline, warnings). baseline: summary, sections {key: [(text, ats, frames)]},
    open_questions, topics, dropped. Raises BaselineInvalid."""
    frame_times = dict(material.frames)
    warnings: List[str] = []
    errors: List[str] = []
    summary = _clean(obj.get("summary")) if isinstance(obj.get("summary"), str) else ""
    if not summary:
        errors.append("summary is empty")
    sections_in = obj.get("sections")
    if not isinstance(sections_in, dict):
        raise BaselineInvalid("sections is missing or not an object")
    sections: Dict[str, List[Tuple[str, List[float], List[str]]]] = {}
    dropped = 0
    for key, _ in SECTION_KEYS:
        items = sections_in.get(key)
        if not isinstance(items, list):
            errors.append("sections.%s is missing or not a list" % key)
            continue
        kept = []
        for claim in items:
            text = _clean(claim.get("text")) if isinstance(claim, dict) and isinstance(
                claim.get("text"), str) else ""
            ev = claim.get("evidence") if isinstance(claim, dict) else None
            ats: List[float] = []
            frames: List[str] = []
            for e in ev if isinstance(ev, list) else []:
                if not isinstance(e, dict):
                    continue
                if "at" in e:
                    t = parse_at(e["at"])
                    if t is not None and t <= material.duration + TIME_SLACK_SECONDS and t not in ats:
                        ats.append(t)
                if "frame" in e:
                    f = e["frame"]
                    if isinstance(f, str) and f in frame_times and f not in frames:
                        frames.append(f)
            if not text or not (ats or frames):
                dropped += 1
                continue
            kept.append((text, sorted(ats), frames))
        sections[key] = kept
    if errors:
        raise BaselineInvalid("; ".join(errors))
    total = sum(len(v) for v in sections.values())
    if dropped:
        warnings.append("dropped %d claims without evidence" % dropped)
    if total < MIN_CLAIMS:
        raise BaselineInvalid("only %d claims have real evidence; at least %d are needed"
                              % (total, MIN_CLAIMS))
    oq = obj.get("open_questions")
    questions = [_clean(q) for q in oq if isinstance(q, str) and _clean(q)] if isinstance(oq, list) else []
    topics: List[str] = []
    allowed = topics_mod.active().slugs
    for t in obj.get("topics") if isinstance(obj.get("topics"), list) else []:
        if t in allowed:
            if t not in topics:
                topics.append(t)
        else:
            warnings.append("topic_dropped")
    return {"summary": summary, "sections": sections, "open_questions": questions,
            "topics": topics, "dropped": dropped, "frame_times": frame_times,
            "duration": material.duration}, warnings


# ------------------------------------------------------------------ render

def _q(s: str) -> str:
    return json.dumps(s, ensure_ascii=False)


def _evidence(ats, frames, frame_times, hours) -> str:
    parts = []
    if ats:
        parts.append("at " + ", ".join(tr.fmt_time(t, hours) for t in ats))
    if frames:
        parts.append("frame at " + ", ".join(
            tr.fmt_time(frame_times[f], hours) for f in sorted(frames, key=lambda f: frame_times[f])))
    return "; ".join(parts)


def render_baseline(baseline: Dict[str, Any], note_rel_path: str, note_title: str, source: str,
                    generated: date) -> str:
    hours = baseline["duration"] >= 3600
    ft = baseline["frame_times"]
    lines = ["---", "title: " + _q("Where we are today"), "role: " + _q("baseline"),
             "source: " + _q(source), "source_note: " + _q(note_rel_path),
             "generated: " + _q(generated.isoformat()),
             "topics: [%s]" % ", ".join(_q(t) for t in baseline["topics"]), "---", "",
             "# Where we are today", "", "## In one paragraph", "", mdsafe.escape(baseline["summary"]), ""]
    for key, heading in SECTION_KEYS:
        lines += ["## " + heading, ""]
        claims = baseline["sections"].get(key) or []
        if not claims:
            lines.append(EMPTY)
        for text, ats, frames in claims:
            lines.append("- %s (%s)" % (mdsafe.escape(text), _evidence(ats, frames, ft, hours)))
        lines.append("")
    lines += ["## Open questions", ""]
    lines += ["- " + mdsafe.escape(q) for q in baseline["open_questions"]] or [EMPTY]
    lines += ["", "## Sources", "",
              "- Film note: [%s](%s)" % (mdsafe.escape(note_title.replace("[", "(").replace("]", ")")), note_rel_path),
              "- Video file: %s" % mdsafe.escape(os.path.basename(source.replace("file://", "", 1)))]
    for t in baseline["topics"]:
        lines.append("- Topic: [%s](topics/%s.md)" % (t, t))
    return "\n".join(lines) + "\n"


# ------------------------------------------------------------------- write

def write_baseline(kb_dir, text: str, force: bool, now: Optional[datetime] = None) -> Path:
    """Refuse to replace without force; with it keep a dated copy first; replace atomically."""
    kb = Path(kb_dir)
    target = kb / "baseline.md"
    kb.mkdir(parents=True, exist_ok=True)
    if target.exists():
        if not force:
            raise FileExistsError("baseline_exists")
        stamp = (now or datetime.now()).strftime("%Y-%m-%d-%H%M%S")
        back = kb / ".backups"
        back.mkdir(exist_ok=True)
        dest = back / ("baseline-%s.md" % stamp)
        n = 2
        while dest.exists():
            dest = back / ("baseline-%s-%d.md" % (stamp, n))
            n += 1
        shutil.copy2(str(target), str(dest))
    fd, tmp = tempfile.mkstemp(dir=str(kb), prefix=".baseline-", suffix=".tmp")
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as fh:
            fh.write(text)
        os.chmod(tmp, 0o644)
        os.replace(tmp, str(target))
    except BaseException:
        try:
            os.unlink(tmp)
        except OSError:
            pass
        raise
    return target


# --------------------------------------------------------------------- run

class _NoDone:
    """Forwards progress but holds back the inner pass's "done": this role says it last."""

    def __init__(self, inner):
        self._inner = inner

    def progress(self, stage, message=""):
        if stage != "done" and self._inner is not None:
            self._inner.progress(stage, message)


def _existing_note(kb_dir, source: str) -> Optional[Tuple[str, str]]:
    for n in kb_index.list_notes(kb_dir):
        if n.source == source:
            return str(Path(kb_dir) / n.rel_path), n.title
    return None


def run_baseline(path, kb_dir, force: bool, emit, *, settings=None, runner=None, claude=None,
                 locate=None, today: Optional[date] = None, now: Optional[datetime] = None) -> Result:
    started = time.time()
    state = {"outcome": "failed", "claims": 0, "dropped": 0, "empty": 0, "frames": 0, "retried": False,
             "tracked": False}

    def finish(result: Result) -> Result:
        state["tracked"] = True
        track("baseline_generated", {
            "outcome": state["outcome"], "forced": bool(force), "claims": state["claims"],
            "claims_dropped": state["dropped"], "empty_sections": state["empty"],
            "frames": state["frames"], "retried": state["retried"],
            "duration_s": int(time.time() - started)})
        return result

    def fail(reason: str, outcome: str = "failed", warnings=None) -> Result:
        state["outcome"] = outcome
        return finish(Result("failed", kind=KIND, error=reason, warnings=list(warnings or [])))

    try:
        return _run(path, kb_dir, force, emit, state, fail, finish, settings=settings,
                    runner=runner, claude=claude, locate=locate, today=today, now=now)
    except Exception:
        # The caller turns this into an "internal" result; the run is still counted.
        if not state["tracked"]:
            state["outcome"] = "failed"
            finish(Result("failed", kind=KIND, error="internal"))
        raise


def _run(path, kb_dir, force, emit, state, fail, finish, *, settings, runner, claude, locate,
         today, now) -> Result:
    video = os.path.abspath(os.path.expanduser(str(path)))
    source = "file://" + video
    target = Path(kb_dir) / "baseline.md"
    if target.exists() and not force:  # before any transcription or Claude call
        return fail("baseline_exists", "refused_exists")
    locate = locate or toolpath.find_tool
    if claude is None:
        claude = SubprocessClaude(executable=locate("claude") or "claude")
    existing = _existing_note(kb_dir, source)
    out: Dict[str, Any] = {}

    def on_prepared(prepared, note_path):
        material = material_from_prepared(prepared)
        state["frames"] = len(material.frames)
        emit.progress("understanding", "writing the picture of where the team is today")
        mission = topics_mod.mission_for(topics_mod.active())
        error = ""
        for attempt in (0, 1):
            prompt = build_prompt(material, mission, error)
            with tempfile.TemporaryDirectory(prefix="magpie-claude-") as cwd:
                try:
                    if material.frames and not (material.slides or material.record):
                        res = claude.run(prompt, add_dirs=[material.frames_dir], timeout=CLAUDE_TIMEOUT, cwd=cwd)
                    else:
                        res = claude.run(prompt, timeout=CLAUDE_TIMEOUT, cwd=cwd, no_tools=True)
                except ClaudeError as e:
                    out["error"] = "claude_limit" if e.reason == "limit" else "claude_failed"
                    return
            try:
                baseline, warns = validate_baseline(parse_baseline(res.text), material)
            except BaselineInvalid as e:
                error = str(e)
                state["retried"] = True
                continue
            out.update(baseline=baseline, warnings=warns, note_path=note_path)
            return
        out["error"] = "baseline_invalid"

    inner_emit = _NoDone(emit)
    res = video_mod.ingest_video(
        video, kb_dir=kb_dir, settings=settings, role="note", progress=inner_emit, runner=runner,
        claude=claude, locate=locate, today=today, on_prepared=on_prepared,
        reuse_note=existing[0] if existing else None)
    if res.status != "ok":
        return fail(res.error or "internal", warnings=res.warnings)
    warnings = list(res.warnings)
    if "error" in out or "baseline" not in out:
        _rebuild(kb_dir)
        return fail(out.get("error", "internal"), "invalid" if out.get("error") == "baseline_invalid"
                    else "failed", warnings)
    baseline = out["baseline"]
    warnings += out["warnings"]
    emit.progress("filing", "writing the baseline page")
    note_path = out["note_path"]
    rel = "notes/" + os.path.basename(note_path)
    text = render_baseline(baseline, rel, res.title or "the film", source, today or date.today())
    try:
        written = write_baseline(kb_dir, text, force, now)
    except FileExistsError:
        _rebuild(kb_dir)  # the film note may be new: list it even though the page was not written
        return fail("baseline_exists", "refused_exists", warnings)
    except OSError:
        _rebuild(kb_dir)
        return fail("kb_write_failed", warnings=warnings)
    claims = sum(len(v) for v in baseline["sections"].values())
    state.update(outcome="written", claims=claims, dropped=baseline["dropped"],
                 empty=sum(1 for v in baseline["sections"].values() if not v))
    emit.progress("done", str(written))
    result = Result("ok", note_path=str(written), title="Where we are today", kind=KIND,
                    warnings=warnings)
    result.source_note_path = note_path
    return finish(result)


def _rebuild(kb_dir) -> None:
    try:
        kb_index.rebuild_tracked(kb_dir, "ingest")
    except Exception:
        pass
