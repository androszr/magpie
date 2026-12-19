"""The knowledge-base note writer: clean names, fixed topics, never overwrites."""
from __future__ import annotations

import json
import os
import re
import tempfile
import unicodedata
import shutil
from dataclasses import dataclass, field
from datetime import date
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

from magpie import kb_index
from magpie.topics import TOPICS as TOPIC_LIST, TOPIC_SLUGS

TOPICS = TOPIC_SLUGS
TOPIC_NAMES = {t.slug: t.name for t in TOPIC_LIST}

KINDS = ("article", "video")
MAX_SLUG = 60


def slugify(text: str) -> str:
    folded = unicodedata.normalize("NFKD", text or "")
    folded = folded.encode("ascii", "ignore").decode("ascii").lower()
    slug = re.sub(r"[^a-z0-9]+", "-", folded).strip("-")
    if len(slug) > MAX_SLUG:
        cut = slug[:MAX_SLUG + 1]
        if cut.endswith("-") or "-" not in cut:
            slug = cut[:MAX_SLUG]
        else:
            slug = cut[:cut.rfind("-")]
        slug = slug.strip("-")
    return slug or "untitled"


@dataclass
class VideoBlock:
    """What a video note adds: timed observations, kept pictures, the full transcript."""
    duration: str = ""
    observations: List[Tuple[str, str, str]] = field(default_factory=list)  # (mm:ss, frame, text)
    thumbs: Dict[str, str] = field(default_factory=dict)  # frame name -> picture file to copy in
    transcript: Optional[str] = None  # rendered "[mm:ss] text" lines; None when there is none


@dataclass
class Note:
    title: str
    source: str
    kind: str
    ingested: date
    topics: List[str]
    summary: str
    why_it_matters: str
    key_points: List[str] = field(default_factory=list)
    source_details: List[str] = field(default_factory=list)
    video: Optional[VideoBlock] = None
    extra_front_matter: Optional[Dict[str, Any]] = None  # additive keys (text, int or bool)
    banner: Optional[str] = None  # a Markdown line shown directly under the front matter
    sections: List[Tuple[str, str]] = field(default_factory=list)  # (heading, body): "In detail"
    takeaways: List[str] = field(default_factory=list)  # "What we could try"
    caveats: List[str] = field(default_factory=list)

    def __post_init__(self):
        if self.kind not in KINDS:
            raise ValueError("kind must be one of %s" % (KINDS,))
        seen = []
        for t in self.topics:
            if t not in TOPICS:
                raise ValueError("unknown topic: %r" % (t,))
            if t not in seen:
                seen.append(t)
        self.topics = seen


def ensure_layout(kb_dir) -> None:
    kb = Path(kb_dir)
    (kb / "notes").mkdir(parents=True, exist_ok=True)
    (kb / "topics").mkdir(parents=True, exist_ok=True)


def _q(s: str) -> str:
    return json.dumps(s, ensure_ascii=False)


TRANSCRIPT_SUFFIX = ".transcript.md"


def is_transcript(name: str) -> bool:
    return str(name).endswith(TRANSCRIPT_SUFFIX)


_RESERVED_KEYS = ("title", "source", "kind", "ingested", "topics", "transcript")
_KEY_RE = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*$")


def _extra_lines(extra: Optional[Dict[str, Any]]) -> List[str]:
    out = []
    for key, value in (extra or {}).items():
        if key in _RESERVED_KEYS or not _KEY_RE.match(str(key)) or value is None:
            continue
        if isinstance(value, bool):
            out.append("%s: %s" % (key, "true" if value else "false"))
        elif isinstance(value, int):
            out.append("%s: %d" % (key, value))
        else:
            out.append("%s: %s" % (key, _q(str(value))))
    return out


def render_note(note: Note, stem: str = "") -> str:
    v = note.video
    extra = note.extra_front_matter or {}
    head = [
        "---",
        "title: %s" % _q(note.title),
        "source: %s" % _q(note.source),
        "kind: %s" % _q(note.kind),
        "ingested: %s" % _q(note.ingested.isoformat()),
    ]
    if v is not None and v.duration and "duration" not in extra:
        head.append("duration: %s" % _q(v.duration))
    if v is not None and v.transcript is not None:
        head.append("transcript: %s" % _q(stem + TRANSCRIPT_SUFFIX))
    head += _extra_lines(extra)
    banner = ["%s" % note.banner.strip(), ""] if note.banner and note.banner.strip() else []
    lines = head + [
        "topics: [%s]" % ", ".join(_q(t) for t in note.topics),
        "---",
        "",
    ] + banner + [
        "# %s" % note.title,
        "",
        "## Summary",
        "",
        note.summary,
        "",
        "## Why it matters for our AI stack",
        "",
        note.why_it_matters,
        "",
        "## Key points",
        "",
    ]
    lines += ["- %s" % p for p in note.key_points]
    if note.sections:
        lines += ["", "## In detail"]
        for heading, body in note.sections:
            lines += ["", "### %s" % heading, "", body]
    if note.takeaways:
        lines += ["", "## What we could try", ""]
        lines += ["- %s" % t for t in note.takeaways]
    if note.caveats:
        lines += ["", "## Caveats", ""]
        lines += ["- %s" % c for c in note.caveats]
    if v is not None and v.observations:
        lines += ["", "## What the video shows", ""]
        for t, frame, text in v.observations:
            lines.append("- **[%s]** %s" % (t, text))
            if frame in v.thumbs:
                lines.append("  ![%s](%s-frames/%s)" % (t, stem, frame))
    lines += ["", "## Source details", ""]
    details = list(note.source_details)
    if v is not None and v.transcript is not None:
        details.insert(0, "Transcript: [full transcript](%s%s)" % (stem, TRANSCRIPT_SUFFIX))
    lines += ["- %s" % d for d in details]
    body = "\n".join(lines) + "\n"
    return kb_index.splice_block(body, kb_index.render_note_topics_block(note.topics),
                                 "topics", note.title)


def find_note_by_youtube_id(kb_dir, video_id: str):
    """(path, front matter) of the note filed for this video id, or None. Never raises."""
    try:
        files = sorted(Path(kb_dir, "notes").glob("*.md"))
    except OSError:
        return None
    for path in files:
        if path.name.startswith(".") or is_transcript(path.name):
            continue
        try:
            with open(str(path), "r", encoding="utf-8", errors="replace") as fh:
                head = fh.read(16384)
            front, _ = kb_index.split_front_matter(head)
        except (OSError, ValueError):
            continue
        if front.get("youtube_id") == video_id:
            return path, front
    return None


def _write_video_note(kb_dir, note: Note, base: str) -> Path:
    """A video note: claim a free stem for transcript + note, then copy the pictures."""
    notes = Path(kb_dir) / "notes"
    v = note.video
    for n in range(1, 100):
        stem = base if n == 1 else "%s-%d" % (base, n)
        target = notes / (stem + ".md")
        side = notes / (stem + TRANSCRIPT_SUFFIX)
        frames = notes / (stem + "-frames")
        if target.exists() or side.exists() or frames.exists():
            continue
        text = render_note(note, stem)
        made = []
        made_frames = False
        try:
            if v.transcript is not None:
                with open(str(side), "x", encoding="utf-8") as fh:
                    fh.write("# Transcript: %s\n\n[Back to the note](%s.md)\n\n%s\n"
                             % (note.title, stem, v.transcript))
                made.append(side)
            if v.thumbs:
                frames.mkdir()
                made_frames = True
                for name, src in v.thumbs.items():
                    shutil.copyfile(src, str(frames / name))
            # The note takes exactly this stem, or the stem is given up: the
            # transcript and pictures above are named for it.
            return _place_note(notes, target, text)
        except FileExistsError:
            pass
        except BaseException:
            _undo_video(made, frames if made_frames else None)
            raise
        _undo_video(made, frames if made_frames else None)
    raise FileExistsError("no free note name for %s" % base)


def _place_note(notes: Path, target: Path, text: str) -> Path:
    """Put the whole note at exactly target, never replacing a name that is taken.

    A private temp file linked into place, so a parallel rebuild never reads a
    half-written note; an exclusive create where the folder refuses hard links.
    Raises FileExistsError when target is taken.
    """
    fd, tmp = tempfile.mkstemp(dir=str(notes), prefix=".magpie-note-", suffix=".tmp")
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as fh:
            fh.write(text)
        os.chmod(tmp, 0o644)
        try:
            os.link(tmp, str(target))
        except FileExistsError:
            raise
        except OSError:
            with open(str(target), "x", encoding="utf-8") as fh:
                fh.write(text)
        return target
    finally:
        try:
            os.unlink(tmp)
        except OSError:
            pass


def _undo_video(files, frames: Optional[Path]) -> None:
    """Remove only what this run created (a name another run made is never ours)."""
    for f in files:
        try:
            os.unlink(str(f))
        except OSError:
            pass
    if frames is not None:
        shutil.rmtree(str(frames), ignore_errors=True)


def write_note(kb_dir, note: Note) -> Path:
    ensure_layout(kb_dir)
    base = "%s-%s" % (note.ingested.isoformat(), slugify(note.title))
    if note.video is not None:
        return _write_video_note(kb_dir, note, base)
    text = render_note(note)
    notes = Path(kb_dir) / "notes"
    # Write the whole note to a private temp file, then link it into place:
    # a parallel rebuild never sees a half-written note, and link() refuses to
    # replace a name that is taken.
    fd, tmp = tempfile.mkstemp(dir=str(notes), prefix=".magpie-note-", suffix=".tmp")
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as fh:
            fh.write(text)
        os.chmod(tmp, 0o644)
        for n in range(1, 100):
            name = "%s.md" % base if n == 1 else "%s-%d.md" % (base, n)
            target = notes / name
            try:
                os.link(tmp, str(target))
                return target
            except FileExistsError:
                continue
            except OSError:
                # A folder whose file system has no hard links (exFAT, some
                # network shares): fall back to an exclusive create.
                return _write_exclusive(notes, base, n, text)
    finally:
        try:
            os.unlink(tmp)
        except OSError:
            pass
    raise FileExistsError("no free note name for %s" % base)


def _write_exclusive(notes: Path, base: str, first: int, text: str) -> Path:
    for n in range(first, 100):
        name = "%s.md" % base if n == 1 else "%s-%d.md" % (base, n)
        target = notes / name
        try:
            with open(str(target), "x", encoding="utf-8") as fh:
                fh.write(text)
            return target
        except FileExistsError:
            continue
    raise FileExistsError("no free note name for %s" % base)
