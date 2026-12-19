"""Turn extracted text into a validated understanding, via the Mac's claude CLI."""
from __future__ import annotations

import re
import tempfile
from dataclasses import dataclass, field
from typing import Any, Dict, List, NamedTuple, Optional, Sequence, Tuple

from magpie import prompts, transcribe as tr
from magpie.claude import ClaudeError, extract_json
from magpie.kb import TOPICS

MAX_CLAUDE_CHARS = 300_000
CLAUDE_TIMEOUT = 300
START = "<<<ARTICLE_TEXT_START>>>"
END = "<<<ARTICLE_TEXT_END>>>"


class UnderstandError(Exception):
    def __init__(self, reason: str):
        super().__init__(reason)
        self.reason = reason


@dataclass
class Understanding:
    title: str
    summary: str
    why_it_matters: str
    key_points: List[str]
    topics: List[str]
    warnings: List[str] = field(default_factory=list)
    visual_notes: List[Tuple[str, str]] = field(default_factory=list)  # (frame file, observation)


def fit_text(text: str) -> Tuple[str, bool, int]:
    """Whole text up to MAX_CLAUDE_CHARS; beyond it, cut at the last paragraph break."""
    total = len(text)
    if total <= MAX_CLAUDE_CHARS:
        return text, False, total
    cut = text.rfind("\n\n", 0, MAX_CLAUDE_CHARS)
    if cut <= 0:
        cut = MAX_CLAUDE_CHARS
    return text[:cut].rstrip(), True, total


def _defang(s: str) -> str:
    """No run of two or more '<' may sit in front of a marker name."""
    return re.sub(r"<{2,}(?=ARTICLE_TEXT_)", "<<", s)


def build_prompt(text: str, meta: Dict[str, Any], kind: str, error: str = "") -> str:
    topics = "\n".join("  - %s" % t for t in TOPICS)
    head = prompts.load("mission.md").rstrip() + "\n\n" + prompts.load("understand.md") \
        .replace("@@TOPICS@@", topics).replace("@@START@@", START).replace("@@END@@", END)
    lines = ["Kind: %s" % kind]
    for label, key in (("Detected title", "title"), ("Author", "author"),
                       ("Published", "published"), ("Site", "site")):
        if meta.get(key):
            lines.append("%s: %s" % (label, _defang(" ".join(str(meta[key]).split()))))
    safe = _defang(text)
    out = head.rstrip() + "\n\n" + "\n".join(lines) + "\n\n" + START + "\n" + safe + "\n" + END + "\n"
    if error:
        out += ("\nYour previous answer was not valid: %s. Reply with the JSON object only.\n" % error)
    return out


def _clean_line(s: str) -> str:
    return re.sub(r"\s+", " ", re.sub(r"[\x00-\x1f\x7f]", " ", s)).strip()


def _points(value: Any) -> List[str]:
    if isinstance(value, str):
        value = re.split(r"\n+", value)
    if not isinstance(value, list):
        return []
    out = []
    for item in value:
        if isinstance(item, str):
            item = re.sub(r"^\s*(?:[-*\u2022]|\d+[.)])\s*", "", item).strip()
            if item:
                out.append(item)
    return out[:12]


def _visual_notes(value: Any, frames: Sequence[str], warnings: List[str]) -> List[Tuple[str, str]]:
    out: List[Tuple[str, str]] = []
    unknown = False
    for item in value if isinstance(value, list) else []:
        if not isinstance(item, dict):
            continue
        frame, obs = item.get("frame"), item.get("observation")
        if not isinstance(frame, str) or not isinstance(obs, str) or not _clean_line(obs):
            continue
        frame = frame.strip().rsplit("/", 1)[-1]
        if frame not in frames:
            unknown = True
            continue
        out.append((frame, _clean_line(obs)))
    if unknown:
        warnings.append("visual_note_unknown_frame")
    return out


def _validate(obj: Dict[str, Any], meta: Dict[str, Any],
              frames: Optional[Sequence[str]] = None) -> Understanding:
    """frames=None: an article (visual_notes never read). A list: a video, notes checked."""
    warnings: List[str] = []
    summary = obj.get("summary")
    why = obj.get("why_it_matters")
    if not isinstance(summary, str) or not summary.strip():
        raise ValueError("summary is empty")
    if not isinstance(why, str) or not why.strip():
        raise ValueError("why_it_matters is empty")
    points = _points(obj.get("key_points"))
    if not points:
        raise ValueError("key_points is empty")
    raw_topics = obj.get("topics")
    if isinstance(raw_topics, str):
        raw_topics = [raw_topics]
    topics: List[str] = []
    dropped = False
    for t in raw_topics if isinstance(raw_topics, list) else []:
        slug = re.sub(r"[\s_]+", "-", str(t).strip().lower())
        if slug in TOPICS:
            if slug not in topics:
                topics.append(slug)
        else:
            dropped = True
    if dropped:
        warnings.append("topic_dropped")
    if not topics:
        warnings.append("no_topics")
    title = obj.get("title")
    title = _clean_line(title) if isinstance(title, str) else ""
    if not title:
        title = _clean_line(str(meta.get("title") or meta.get("site") or "Untitled"))
    notes = _visual_notes(obj.get("visual_notes"), frames, warnings) if frames is not None else []
    return Understanding(title, summary.strip(), why.strip(), points, topics, warnings, notes)


def understand(text: str, meta: Dict[str, Any], *, kind: str, claude) -> Understanding:
    error = ""
    warnings: List[str] = []
    for attempt in (0, 1):
        prompt = build_prompt(text, meta, kind, error)
        with tempfile.TemporaryDirectory(prefix="magpie-claude-") as cwd:
            try:
                res = claude.run(prompt, timeout=CLAUDE_TIMEOUT, cwd=cwd, no_tools=True)
            except ClaudeError:
                raise UnderstandError("claude_failed")
        try:
            result = _validate(extract_json(res.text), meta)
            result.warnings = warnings + result.warnings
            return result
        except (ClaudeError, ValueError) as e:
            error = "unreadable JSON" if isinstance(e, ClaudeError) else str(e)
            if attempt == 0:
                warnings.append("claude_retried")
    raise UnderstandError("invalid_claude_output")


# ---- video: slide reading (batches of frames beside the transcript) ---------------------

FRAMES_PER_READ = 30
SLIDE_CALLS_MAX = 40            # test_understand pins this to ceil(frames.MAX_FRAMES / FRAMES_PER_READ)
SLIDES_TIMEOUT = 600
SLIDE_TEXT_MAX_CHARS = 2000
BATCH_TRANSCRIPT_CHARS = 20_000
SLIDE_RECORD_MAX_CHARS = 200_000
SLIDES_START = "<<<SLIDE_TRANSCRIPT_START>>>"
SLIDES_END = "<<<SLIDE_TRANSCRIPT_END>>>"
_FRAME_NAME = re.compile(r"f_\d{4,}\.jpg")


class SlideEntry(NamedTuple):
    frame: str
    t: float
    title: str
    text: str


class SlideRead(NamedTuple):
    entries: List[SlideEntry]
    calls: int
    missing: List[str]
    warnings: List[str]


def _slide_line(ts: str, entry: SlideEntry) -> str:
    body = entry.title
    if entry.text:
        body = "%s: %s" % (entry.title, entry.text) if entry.title else entry.text
    return "[%s] %s \u2014 %s" % (ts, entry.frame, body)


def render_slide_record(entries: Sequence[SlideEntry], hours: bool = False) -> str:
    return "\n".join(_slide_line(tr.fmt_time(e.t, hours), e) for e in entries)


def _clean_slide_text(value: Any) -> str:
    if not isinstance(value, str):
        if isinstance(value, list):
            value = "\n".join(str(v) for v in value)
        else:
            return ""
    lines = [_clean_line(line) for line in re.split(r"[\r\n]+", value)]
    return " | ".join(line for line in lines if line)[:SLIDE_TEXT_MAX_CHARS]


def _slide_entries(obj: Any, batch: Sequence[Tuple[str, float]]) -> List[SlideEntry]:
    times = dict(batch)
    raw = obj.get("slides") if isinstance(obj, dict) else None
    if not isinstance(raw, list):
        raise ValueError("slides is not a list")
    got: Dict[str, SlideEntry] = {}
    for item in raw:
        if not isinstance(item, dict) or not isinstance(item.get("frame"), str):
            continue
        name = item["frame"].strip().rsplit("/", 1)[-1]
        if name not in times or name in got:
            continue
        title = _clean_slide_text(item.get("title"))[:300]
        text = _clean_slide_text(item.get("text"))
        if not title and not text:
            continue
        got[name] = SlideEntry(name, times[name], title, text)
    if not got:
        raise ValueError("slides had no valid entry for the frames listed")
    return [got[n] for n, _ in batch if n in got]


def defang_markers(s: str) -> str:
    """No run of two or more '<' may sit in front of any START/END marker name these prompts use."""
    return re.sub(r"<{2,}(?=[A-Z][A-Z_]*_(?:START|END))", "<<", s)


def _defang_slides(s: str) -> str:
    return re.sub(r"<{2,}(?=SLIDE_TRANSCRIPT_)", "<<", s)


def _window_text(segments: Sequence[tr.Segment], lo: float, hi: float) -> str:
    lines = [tr.render_line(seg) for seg in segments if lo <= seg.start < hi]
    out, size = [], 0
    for line in lines:
        if size + len(line) + 1 > BATCH_TRANSCRIPT_CHARS:
            break
        out.append(line)
        size += len(line) + 1
    return "\n".join(out) if out else "(nothing was said)"


def build_slides_prompt(batch: Sequence[Tuple[str, float]], frames_dir: str, transcript: str,
                        hours: bool, error: str = "") -> str:
    listing = "\n".join("  - %s  (%s)  %s/%s" % (n, tr.fmt_time(t, hours), frames_dir.rstrip("/"), n)
                        for n, t in batch)
    body = prompts.load("slides.md").replace("@@FRAMES@@", listing) \
        .replace("@@START@@", SLIDES_START).replace("@@END@@", SLIDES_END)
    out = (prompts.load("mission.md").rstrip() + "\n\n" + body.rstrip() + "\n\n"
           + SLIDES_START + "\n" + _defang_slides(transcript) + "\n" + SLIDES_END + "\n")
    if error:
        out += "\nYour previous answer was not valid: %s. Reply with the JSON object only.\n" % error
    return out


def read_slides(frames: Sequence[Tuple[str, float]], frames_dir: str, segments: Sequence[tr.Segment],
                *, claude, progress=None) -> SlideRead:
    """Write down the words on every frame, FRAMES_PER_READ at a time, beside what was said then.

    A batch that cannot be read is counted missing and reading goes on: never raises.
    """
    frames = list(frames)
    entries: List[SlideEntry] = []
    missing: List[str] = []
    warnings: List[str] = []
    calls = 0
    hours = bool(frames) and max(t for _, t in frames) >= 3600
    batches = [frames[i:i + FRAMES_PER_READ] for i in range(0, len(frames), FRAMES_PER_READ)]
    done = 0
    for i, batch in enumerate(batches):
        if progress is not None:
            progress.progress("understanding", "reading the slides: pictures %d\u2013%d of %d"
                              % (done + 1, done + len(batch), len(frames)))
        done += len(batch)
        lo = 0.0 if i == 0 else batch[0][1]
        hi = batches[i + 1][0][1] if i + 1 < len(batches) else float("inf")
        transcript = _window_text(segments, lo, hi)
        error = ""
        got: Optional[List[SlideEntry]] = None
        for attempt in (0, 1):
            prompt = build_slides_prompt(batch, frames_dir, transcript, hours, error)
            calls += 1
            try:
                with tempfile.TemporaryDirectory(prefix="magpie-claude-") as cwd:
                    res = claude.run(prompt, add_dirs=[frames_dir], timeout=SLIDES_TIMEOUT, cwd=cwd)
            except ClaudeError:
                break
            try:
                got = _slide_entries(extract_json(res.text), batch)
                break
            except (ClaudeError, ValueError) as e:
                error = "unreadable JSON" if isinstance(e, ClaudeError) else str(e)
        if got is None:
            missing.extend(n for n, _ in batch)
            continue
        entries.extend(got)
        have = {e.frame for e in got}
        missing.extend(n for n, _ in batch if n not in have)
    if missing:
        warnings.append("slides_partly_read")
    return SlideRead(entries, calls, missing, warnings)


# ---- video: transcript (or chunk points) plus key frames -------------------------------

CHUNK_START = "<<<TRANSCRIPT_PIECE_START>>>"
CHUNK_END = "<<<TRANSCRIPT_PIECE_END>>>"


def _video_head(section: int) -> str:
    return prompts.load("video.md").split("=====CHUNK=====\n")[section]


def _record_listing(frames: Sequence[Tuple[str, str]], slides: Sequence[SlideEntry]) -> Tuple[str, bool]:
    """The slide record for the final prompt, capped; (text, truncated)."""
    by_name = {e.frame: e for e in slides}
    lines: List[str] = []
    size = 0
    truncated = False
    for n, ts in frames:
        e = by_name.get(n)
        if truncated or e is None:
            line = "  - %s (%s) \u2014 %s" % (n, ts, "not read" if e is None else "see the transcript page")
        else:
            line = "  - " + _slide_line(ts, e._replace(title=defang_markers(e.title),
                                                        text=defang_markers(e.text)))
            if size + len(line) + 1 > SLIDE_RECORD_MAX_CHARS:
                truncated = True
                line = "  - %s (%s) \u2014 see the transcript page" % (n, ts)
        size += len(line) + 1
        lines.append(line)
    return "\n".join(lines), truncated


def build_video_prompt(context: str, meta: Dict[str, Any], frames: Sequence[Tuple[str, str]],
                       frames_dir: str, error: str = "",
                       slides: Optional[Sequence[SlideEntry]] = None) -> str:
    """frames: (file name, "mm:ss"). context: transcript lines or chunk points, plus description."""
    topics = "\n".join("  - %s" % t for t in TOPICS)
    head = prompts.load("mission.md").rstrip() + "\n\n" + prompts.load("understand.md") \
        .replace("@@TOPICS@@", topics).replace("@@START@@", START).replace("@@END@@", END)
    if slides is not None:
        listing, _ = _record_listing(frames, slides)
    else:
        listing = ("(no slide record was made: open each file below with the Read tool to see it)\n"
                   + "\n".join("  - %s  (%s)  %s/%s" % (n, t, frames_dir.rstrip("/"), n) for n, t in frames))
    video = _video_head(0).replace("@@FRAMES@@", listing)
    lines = ["Kind: video"]
    for label, key in (("Detected title", "title"), ("Channel", "channel"),
                       ("Published", "published"), ("Duration", "duration")):
        if meta.get(key):
            lines.append("%s: %s" % (label, _defang(" ".join(str(meta[key]).split()))))
    out = (head.rstrip() + "\n\n" + video.rstrip() + "\n\n" + "\n".join(lines) + "\n\n"
           + START + "\n" + _defang(context) + "\n" + END + "\n")
    if error:
        out += "\nYour previous answer was not valid: %s. Reply with the JSON object only.\n" % error
    return out


def understand_video(context: str, meta: Dict[str, Any], frames: Sequence[Tuple[str, str]],
                     frames_dir: str, *, claude, slides: Optional[Sequence[SlideEntry]] = None) -> Understanding:
    """One final pass. With `slides` (the written record) Claude gets no tools at all;
    without, it may Read the frames folder and nothing else.

    Empty or unusable visual notes while frames exist cost one retry, then the
    warning no_visual_notes; the note is still filed.
    """
    names = [n for n, _ in frames]
    error = ""
    warnings: List[str] = []
    if slides is not None and names and _record_listing(frames, slides)[1]:
        warnings.append("slides_truncated")
    result: Optional[Understanding] = None
    for attempt in (0, 1):
        prompt = build_video_prompt(context, meta, frames, frames_dir, error, slides)
        with tempfile.TemporaryDirectory(prefix="magpie-claude-") as cwd:
            try:
                if names and slides is None:
                    res = claude.run(prompt, add_dirs=[frames_dir], timeout=CLAUDE_TIMEOUT, cwd=cwd)
                else:
                    res = claude.run(prompt, timeout=CLAUDE_TIMEOUT, cwd=cwd, no_tools=True)
            except ClaudeError:
                raise UnderstandError("claude_failed")
        try:
            got = _validate(extract_json(res.text), meta, frames=names)
        except (ClaudeError, ValueError) as e:
            error = "unreadable JSON" if isinstance(e, ClaudeError) else str(e)
            if attempt == 0:
                warnings.append("claude_retried")
            continue
        warnings.extend(w for w in got.warnings if w not in warnings)
        got.warnings = warnings
        result = got
        if got.visual_notes or not names:
            return got
        error = ("visual_notes had no valid item: cite frames by file name from the slide record"
                 if slides is not None else
                 "visual_notes had no valid item: Read the frame files and cite them by file name")
        if attempt == 0:
            warnings.append("claude_retried")
    if result is None:
        raise UnderstandError("invalid_claude_output")
    result.warnings.append("no_visual_notes")
    return result


def _points_text(obj: Dict[str, Any]) -> List[Tuple[str, str]]:
    raw = obj.get("points")
    if not isinstance(raw, list):
        raise ValueError("points is not a list")
    out = []
    for item in raw:
        if isinstance(item, dict) and isinstance(item.get("text"), str) and item["text"].strip():
            t = item.get("t")
            out.append((_clean_line(str(t)) if isinstance(t, (str, int, float)) else "", _clean_line(item["text"])))
    if not out:
        raise ValueError("points is empty")
    return out[:40]


def summarise_chunk(piece: str, *, claude) -> List[Tuple[str, str]]:
    """Points ("mm:ss", text) for one piece of a long transcript. No tools, no frames."""
    error = ""
    for attempt in (0, 1):
        body = _video_head(1).replace("@@START@@", CHUNK_START).replace("@@END@@", CHUNK_END)
        safe = re.sub(r"<{2,}(?=TRANSCRIPT_PIECE_)", "<<", piece)
        prompt = (prompts.load("mission.md").rstrip() + "\n\n" + body.rstrip() + "\n\n"
                  + CHUNK_START + "\n" + safe + "\n" + CHUNK_END + "\n")
        if error:
            prompt += "\nYour previous answer was not valid: %s. Reply with the JSON object only.\n" % error
        with tempfile.TemporaryDirectory(prefix="magpie-claude-") as cwd:
            try:
                res = claude.run(prompt, timeout=CLAUDE_TIMEOUT, cwd=cwd, no_tools=True)
            except ClaudeError:
                raise UnderstandError("claude_failed")
        try:
            return _points_text(extract_json(res.text))
        except (ClaudeError, ValueError) as e:
            error = "unreadable JSON" if isinstance(e, ClaudeError) else str(e)
    raise UnderstandError("invalid_claude_output")
