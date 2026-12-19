"""Turn extracted text into a validated understanding, via the Mac's claude CLI."""
from __future__ import annotations

import re
import tempfile
from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional, Sequence, Tuple

from magpie import prompts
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
    sections: List[Tuple[str, str]] = field(default_factory=list)  # (heading, body), in order
    takeaways: List[str] = field(default_factory=list)
    caveats: List[str] = field(default_factory=list)


MAX_KEY_POINTS = 20
MAX_SECTIONS = 12


def depth_line(chars: int) -> str:
    """How much note a source of this length deserves: a longer item keeps more of itself."""
    if chars < 5_000:
        points, sections = "5 to 8", "2 to 3"
    elif chars < 20_000:
        points, sections = "8 to 12", "3 to 6"
    elif chars < 60_000:
        points, sections = "12 to 16", "5 to 9"
    else:
        points, sections = "15 to 20", "8 to 12"
    return ("DEPTH: the item is about %d characters long. Give %s key points and %s sections."
            % (chars, points, sections))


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
    lines.append(depth_line(len(text)))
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
    return out[:MAX_KEY_POINTS]


def _sections(value: Any) -> List[Tuple[str, str]]:
    out: List[Tuple[str, str]] = []
    for item in value if isinstance(value, list) else []:
        if not isinstance(item, dict):
            continue
        heading, body = item.get("heading"), item.get("body")
        if not isinstance(heading, str) or not isinstance(body, str):
            continue
        heading = _clean_line(heading).lstrip("#").strip()
        body = body.strip()
        if heading and body:
            out.append((heading, body))
    return out[:MAX_SECTIONS]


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
    return Understanding(title, summary.strip(), why.strip(), points, topics, warnings, notes,
                         sections=_sections(obj.get("sections")),
                         takeaways=_points(obj.get("takeaways"))[:8],
                         caveats=_points(obj.get("caveats"))[:6])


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


# ---- video: transcript (or chunk points) plus key frames -------------------------------

CHUNK_START = "<<<TRANSCRIPT_PIECE_START>>>"
CHUNK_END = "<<<TRANSCRIPT_PIECE_END>>>"


def _video_head(section: int) -> str:
    return prompts.load("video.md").split("=====CHUNK=====\n")[section]


def build_video_prompt(context: str, meta: Dict[str, Any], frames: Sequence[Tuple[str, str]],
                       frames_dir: str, error: str = "") -> str:
    """frames: (file name, "mm:ss"). context: transcript lines or chunk points, plus description."""
    topics = "\n".join("  - %s" % t for t in TOPICS)
    head = prompts.load("mission.md").rstrip() + "\n\n" + prompts.load("understand.md") \
        .replace("@@TOPICS@@", topics).replace("@@START@@", START).replace("@@END@@", END)
    listing = "\n".join("  - %s  (%s)  %s/%s" % (n, t, frames_dir.rstrip("/"), n) for n, t in frames)
    video = _video_head(0).replace("@@FRAMES@@", listing)
    lines = ["Kind: video"]
    for label, key in (("Detected title", "title"), ("Channel", "channel"),
                       ("Published", "published"), ("Duration", "duration")):
        if meta.get(key):
            lines.append("%s: %s" % (label, _defang(" ".join(str(meta[key]).split()))))
    lines.append(depth_line(len(context)))
    out = (head.rstrip() + "\n\n" + video.rstrip() + "\n\n" + "\n".join(lines) + "\n\n"
           + START + "\n" + _defang(context) + "\n" + END + "\n")
    if error:
        out += "\nYour previous answer was not valid: %s. Reply with the JSON object only.\n" % error
    return out


def understand_video(context: str, meta: Dict[str, Any], frames: Sequence[Tuple[str, str]],
                     frames_dir: str, *, claude) -> Understanding:
    """One final pass. Claude may Read the frames folder and nothing else.

    Empty or unusable visual notes while frames exist cost one retry, then the
    warning no_visual_notes; the note is still filed.
    """
    names = [n for n, _ in frames]
    error = ""
    warnings: List[str] = []
    result: Optional[Understanding] = None
    for attempt in (0, 1):
        prompt = build_video_prompt(context, meta, frames, frames_dir, error)
        with tempfile.TemporaryDirectory(prefix="magpie-claude-") as cwd:
            try:
                if names:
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
        error = "visual_notes had no valid item: Read the frame files and cite them by file name"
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
