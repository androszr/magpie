"""The knowledge-base note writer: clean names, fixed topics, never overwrites."""
from __future__ import annotations

import json
import os
import re
import tempfile
import unicodedata
import shutil
from dataclasses import dataclass, field, replace
from datetime import date
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional, Tuple

from magpie import kb_index, links, mdsafe
from magpie import topics as topics_mod
from magpie.analytics import track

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
    frames: List[Tuple[str, str]] = field(default_factory=list)  # (mm:ss, frame): every frame, in order
    slides: Optional[str] = None  # rendered slide record ("[mm:ss] f_0001.jpg \u2014 title: text" lines)

    @property
    def has_sidecar(self) -> bool:
        return self.transcript is not None or bool(self.slides)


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
    summary_line: str = ""  # one sentence; front matter `summary` (only when non-empty)
    vendors: List[str] = field(default_factory=list)
    models: List[str] = field(default_factory=list)
    tools: List[str] = field(default_factory=list)
    tags: List[str] = field(default_factory=list)
    baseline_relation: str = ""  # one of BASELINE_WORDS; "" when none
    baseline_note: str = ""
    source_link: str = ""  # file name of the full text beside the note, "" when none

    def __post_init__(self):
        if self.kind not in KINDS:
            raise ValueError("kind must be one of %s" % (KINDS,))
        seen = []
        allowed = topics_mod.active().slugs
        for t in self.topics:
            if t not in allowed:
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
SOURCE_SUFFIX = ".source.md"
FRAMES_SUFFIX = "-frames"
BASELINE_WORDS = {"new": "New", "confirms": "Confirms it", "extends": "Extends it",
                  "contradicts": "Contradicts it", "unrelated": "Unrelated"}


def is_transcript(name: str) -> bool:
    return str(name).endswith(TRANSCRIPT_SUFFIX)


def is_source(name: str) -> bool:
    return str(name).endswith(SOURCE_SUFFIX)


def note_family(notes: Path, stem: str) -> List[Path]:
    """The note and every file filed with it: `<stem>.md`, then each `<stem>.<x>` that is not another
    note, then the `<stem>-frames` folder. Never a neighbour such as `<stem>-2.md`."""
    notes = Path(notes)
    out = [notes / (stem + ".md")]
    rest = []
    names = sorted(os.listdir(str(notes)))
    # Longer-named notes (`<stem>.y.md`) that own their own sidecars: never take those.
    owners = [n[:-3] for n in names
              if n.startswith(stem + ".") and n != stem + ".md" and n.endswith(".md") and not (is_transcript(n) or is_source(n))]
    for name in names:
        if name.startswith(".") or name == stem + ".md" or not name.startswith(stem + "."):
            continue
        if name.endswith(".md") and not (is_transcript(name) or is_source(name)):
            continue
        if any(name.startswith(p + ".") or name == p + FRAMES_SUFFIX for p in owners):
            continue
        rest.append(notes / name)
    out += rest
    frames = notes / (stem + FRAMES_SUFFIX)
    if frames.is_dir():
        out.append(frames)
    return out


_RESERVED_KEYS = ("title", "source", "kind", "ingested", "topics", "transcript",
                  "summary", "vendors", "models", "tools", "tags", "baseline")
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
    esc = mdsafe.escape
    v = note.video
    extra = note.extra_front_matter or {}
    head = [
        "---",
        "title: %s" % _q(note.title),
        "source: %s" % _q(links.scrub_url(note.source).url),
        "kind: %s" % _q(note.kind),
        "ingested: %s" % _q(note.ingested.isoformat()),
    ]
    if v is not None and v.duration and "duration" not in extra:
        head.append("duration: %s" % _q(v.duration))
    if v is not None and v.has_sidecar:
        head.append("transcript: %s" % _q(stem + TRANSCRIPT_SUFFIX))
    head += _extra_lines(extra)
    enrich = []
    if note.summary_line:
        enrich.append("summary: %s" % _q(note.summary_line))
    for key in ("vendors", "models", "tools", "tags"):
        values = getattr(note, key)
        if values:
            enrich.append("%s: [%s]" % (key, ", ".join(_q(x) for x in values)))
    if note.baseline_relation in BASELINE_WORDS:
        enrich.append("baseline: %s" % _q(note.baseline_relation))
    banner = ["%s" % note.banner.strip(), ""] if note.banner and note.banner.strip() else []
    lines = head + [
        "topics: [%s]" % ", ".join(_q(t) for t in note.topics),
    ] + enrich + [
        "---",
        "",
    ] + banner + [
        "# %s" % esc(note.title),
        "",
        "## Summary",
        "",
        esc(note.summary),
        "",
        "## Why it matters for our AI stack" if topics_mod.active().builtin else "## Why it matters",
        "",
        esc(note.why_it_matters),
        "",
    ]
    if note.baseline_relation in BASELINE_WORDS:
        lines += ["## Against where we are today", "",
                  ("**%s.** %s" % (BASELINE_WORDS[note.baseline_relation], esc(note.baseline_note))).strip(), "",
                  "[Where we are today](../baseline.md)", ""]
    lines += ["## Key points", ""]
    lines += ["- %s" % esc(p) for p in note.key_points]
    if note.sections:
        lines += ["", "## In detail"]
        for heading, body in note.sections:
            lines += ["", "### %s" % esc(heading), "", esc(body)]
    if note.takeaways:
        lines += ["", "## What we could try", ""]
        lines += ["- %s" % esc(t) for t in note.takeaways]
    if note.caveats:
        lines += ["", "## Caveats", ""]
        lines += ["- %s" % esc(c) for c in note.caveats]
    if v is not None and v.observations:
        lines += ["", "## What the video shows", ""]
        for t, frame, text in v.observations:
            lines.append("- **[%s]** %s" % (t, esc(text)))
            if frame in v.thumbs:
                lines.append("  ![%s](%s%s/%s)" % (t, stem, FRAMES_SUFFIX, frame))
    if v is not None and any(frame in v.thumbs for _, frame in v.frames):
        lines += ["", "## Every frame", ""]
        for t, frame in v.frames:
            if frame in v.thumbs:
                lines.append("- **[%s]** ![%s](%s%s/%s)" % (t, t, stem, FRAMES_SUFFIX, frame))
    lines += ["", "## Source details", ""]
    details = [esc(d) for d in note.source_details]
    if note.source_link:
        details.append("Full text: [source text](%s)" % note.source_link)
    if v is not None and v.has_sidecar:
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
        if path.name.startswith(".") or is_transcript(path.name) or is_source(path.name):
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
        frames = notes / (stem + FRAMES_SUFFIX)
        if target.exists() or side.exists() or frames.exists():
            continue
        text = render_note(note, stem)
        made = []
        made_frames = False
        try:
            if v.has_sidecar:
                body = (mdsafe.escape_transcript(v.transcript) if v.transcript is not None
                        else "No spoken words were found.")
                if v.slides:
                    body += "\n\n## On screen\n\n" + mdsafe.escape_transcript(v.slides)
                with open(str(side), "x", encoding="utf-8") as fh:
                    fh.write("# Transcript: %s\n\n[Back to the note](%s.md)\n\n%s\n"
                             % (mdsafe.escape(note.title), stem, body))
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


def _write_with_side_files(notes: Path, note: Note, base: str,
                           side_files: Dict[str, Callable[[str], str]],
                           warnings: List[str]) -> Optional[Path]:
    """Claim one stem for the note and its side files; the side files are written first,
    so the note never links to a file that does not exist. None: a side file could not
    be written (nothing of ours is left behind) and the caller files the note plain."""
    for n in range(1, 100):
        stem = base if n == 1 else "%s-%d" % (base, n)
        target = notes / (stem + ".md")
        sides = [(notes / (stem + suffix), build) for suffix, build in side_files.items()]
        if target.exists() or any(p.exists() for p, _ in sides):
            continue
        made: List[Path] = []
        try:
            for path, build in sides:
                with open(str(path), "x", encoding="utf-8") as fh:
                    made.append(path)  # ours from the moment it exists, even if the write fails
                    fh.write(build(stem))
        except FileExistsError:
            _undo_video(made, None)
            continue
        except OSError:
            _undo_video(made, None)
            path_missing = [p.name for p, _ in sides]
            warnings.append("source_text_not_saved" if any(is_source(x) for x in path_missing)
                            else "side_file_not_saved")
            return None
        try:
            return _place_note(notes, target, render_note(replace(
                note, source_link=next((p.name for p, _ in sides if is_source(p.name)), ""))))
        except FileExistsError:
            _undo_video(made, None)
        except BaseException:
            _undo_video(made, None)
            raise
    raise FileExistsError("no free note name for %s" % base)


def _untrusted_fields(note: Note) -> List[str]:
    out = [note.title, note.summary, note.why_it_matters, note.baseline_note]
    out += list(note.key_points) + list(note.takeaways) + list(note.caveats)
    out += list(note.source_details)
    for heading, body in note.sections:
        out += [heading, body]
    if note.video is not None:
        out += [text for _, _, text in note.video.observations]
    return [str(f) for f in out if f]


def _count_escaped(note: Note) -> Tuple[int, int]:
    """(characters escaped in the note's fields, in its transcript and slide record)."""
    body = sum(len(mdsafe.escape(f)) - len(f) for f in _untrusted_fields(note))
    side = 0
    v = note.video
    if v is not None:
        for t in (v.transcript, v.slides):
            if t:
                side += len(mdsafe.escape_transcript(t)) - len(t)
    return body, side


def _track_escaped(note: Note) -> None:
    body, side = _count_escaped(note)
    total = body + side
    if total > 0:
        track("note_markup_escaped", {
            "kind": note.kind,
            "escaped_bucket": "1" if total == 1 else ("2-9" if total < 10 else "10+"),
            "in_transcript": side > 0})


def write_note(kb_dir, note: Note, side_files: Optional[Dict[str, Callable[[str], str]]] = None,
               warnings: Optional[List[str]] = None) -> Path:
    """side_files: {suffix: builder(stem) -> text}, written beside a non-video note.
    Failures add a warning code to `warnings` and the note is still filed, unlinked."""
    path = _write_note(kb_dir, note, side_files, warnings)
    try:  # counting is a measurement; it never fails a note that is already filed
        _track_escaped(note)
    except Exception:
        pass
    return path


def _write_note(kb_dir, note: Note, side_files: Optional[Dict[str, Callable[[str], str]]] = None,
                warnings: Optional[List[str]] = None) -> Path:
    ensure_layout(kb_dir)
    base = "%s-%s" % (note.ingested.isoformat(), slugify(note.title))
    if note.video is not None:
        return _write_video_note(kb_dir, note, base)
    if side_files:
        got = _write_with_side_files(Path(kb_dir) / "notes", note, base, side_files,
                                     warnings if warnings is not None else [])
        if got is not None:
            return got
    text = render_note(replace(note, source_link=""))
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
