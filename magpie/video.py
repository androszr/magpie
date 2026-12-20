"""Video ingest from a file on this Mac: transcript, key frames, one note.

probe -> transcribing -> cutting_frames -> understanding -> filing. ffmpeg and
MacWhisper's `mw` do the transcribing and frame-cutting; Claude only
understands. The Mac reads the words on every key frame itself (Apple Vision, `slide_ocr`) and
code writes the slide record; Claude writes the note from that record and may open a few diagram
pictures. Only when the Mac cannot read them does Claude read the pictures in batches (Read only).
Nothing leaves the Mac except what the Mac's own Claude CLI sends.
"""
from __future__ import annotations

import os
import shutil
import tempfile
import time
from datetime import date
from pathlib import Path
from typing import Any, Callable, Dict, List, NamedTuple, Optional, Sequence, Tuple, Union

from magpie import frames as frames_mod
from magpie import entities, kb, kb_index, slide_ocr, toolpath, tools, transcribe as tr, understand as understand_mod
from magpie.analytics import track
from magpie.claude import SubprocessClaude
from magpie.progress import Result
from magpie.settings import DEFAULTS

KIND = "video"
ONE_PASS_CHARS = 60_000
CHUNK_CHARS = 40_000
MAX_CHUNKS = 8

WARNING_WORDS = {
    "no_audio": "the video has no spoken words to transcribe",
    "no_speech": "no speech was found in the sound",
    "transcript_from_captions": "the words come from the video's own captions, not from transcribing",
    "transcript_truncated": "the talk was long: only the first %d pieces were read" % MAX_CHUNKS,
    "visual_note_unknown_frame": "Claude cited a picture that was not offered; that line was dropped",
    "no_visual_notes": "Claude gave no usable description of the pictures",
    "slides_partly_read": "some pictures could not be read; their slides are missing from the record",
    "slides_truncated": ("the slide record was long: the last slides went to the note by time only; "
                         "the full record is on the transcript page"),
    "frames_thinned": ("the video changed more often than %d pictures allow: backup pictures "
                       "were dropped first"),
    "slides_read_by_claude": "the Mac could not read the slides itself, so Claude read the pictures",
}
READ_BY = {"ocr": "on this Mac", "claude": "by Claude", "none": "\u2014"}


class Prepared(NamedTuple):
    """What one pass over a video produced, for a caller that wants to reuse it
    (the baseline role asks Claude a second question about the same material)."""
    segments: List[tr.Segment]
    frames: List[frames_mod.Frame]
    frames_dir: str
    duration: float
    slides: Tuple = ()  # understand.SlideEntry per picture that was written down
    slides_blank: Tuple = ()  # pictures with no text on screen
    slide_reader: str = ""    # ocr | claude | none


class VideoError(Exception):
    def __init__(self, reason: str):
        super().__init__(reason)
        self.reason = reason


def ingest_source(source: str, kb_dir, role: str, emitter, settings) -> Result:
    """The registry entry for kind "video": a file on this Mac, or a YouTube link."""
    path = Path(os.path.expanduser(str(source)))
    if not path.is_file():
        from magpie import youtube_ingest
        if youtube_ingest.is_youtube_url(str(source)):
            return youtube_ingest.ingest_youtube(str(source), kb_dir, emitter, settings, role=role)
        return Result("failed", kind=KIND, error="not_implemented")
    return ingest_video(str(path), kb_dir=kb_dir, settings=settings, role=role, progress=emitter)


def _captions_segments(captions) -> List[tr.Segment]:
    if not captions:
        return []
    if isinstance(captions, str):
        segs = tr.parse_srt(captions)
        if segs:
            return segs
        text = " ".join(captions.split())
        return [tr.Segment(0.0, 0.0, text)] if text else []
    return [s if isinstance(s, tr.Segment) else tr.Segment(*s) for s in captions]


CAPTIONS_HEADING = ("YouTube captions (context only \u2014 may be auto-generated; "
                    "the transcript above is the primary source)")
CAPTIONS_MAX_CHARS = 60_000


def _captions_block(captions: Union[None, str, list]) -> str:
    """Captions as background after the transcript, never as the primary source."""
    if isinstance(captions, list):
        text = " ".join(s.text if isinstance(s, tr.Segment) else str(s[2]) for s in captions)
    else:
        text = str(captions or "")
    plain = " ".join(text.split())
    if not plain:
        return ""
    cut = len(plain) > CAPTIONS_MAX_CHARS
    return "\n\n%s:\n%s%s" % (CAPTIONS_HEADING, plain[:CAPTIONS_MAX_CHARS],
                               "\n(captions cut here: they were longer)" if cut else "")


def _context(segments: Sequence[tr.Segment], claude, description: Optional[str], emitter,
             captions_after: str = ""):
    """(context text, chunk count, warnings): the whole transcript, or points piece by piece."""
    warnings: List[str] = []
    rendered = tr.render_transcript(list(segments))
    extra = ""
    if description:
        extra = "Video description (from the uploader):\n%s\n\n" % description.strip()[:5000]
    if len(rendered) <= ONE_PASS_CHARS:
        return (extra + ("Transcript:\n" + rendered if rendered else "Transcript: none")
                + captions_after), (1 if rendered else 0), warnings
    chunks = tr.chunk_segments(list(segments), CHUNK_CHARS)
    if len(chunks) > MAX_CHUNKS:
        chunks = chunks[:MAX_CHUNKS]
        warnings.append("transcript_truncated")
    lines = []
    for i, chunk in enumerate(chunks, 1):
        emitter.progress("understanding", "reading piece %d of %d of the talk" % (i, len(chunks)))
        for t, text in understand_mod.summarise_chunk(tr.render_transcript(chunk), claude=claude):
            lines.append("[%s] %s" % (t, text) if t else text)
    return (extra + "The talk was long, so these are points summarised piece by piece, in order:\n"
            + "\n".join(lines) + captions_after), len(chunks), warnings


def ingest_video(video_path, *, kb_dir, settings: Optional[Dict[str, Any]] = None,
                 metadata: Optional[Dict[str, Any]] = None, captions: Union[None, str, list] = None,
                 description: Optional[str] = None, role: str = "note", progress=None,
                 runner: Optional[Callable] = None, claude=None, locate: Optional[Callable] = None,
                 today: Optional[date] = None,
                 extra_front_matter: Optional[Dict[str, Any]] = None,
                 extra_details: Optional[List[str]] = None,
                 on_prepared: Optional[Callable] = None,
                 reuse_note: Optional[str] = None, ocr=None) -> Result:
    """on_prepared(Prepared, note_path) runs while the frames folder still exists, after
    the note is filed. reuse_note (an existing note's path) skips understanding and
    filing: the transcript and frames are still prepared for on_prepared. ocr: the slide reader
    (default slide_ocr.VisionReader(); a test passes a fake)."""
    started = time.time()
    metadata = metadata or {}
    runner = runner or tools.quiet_runner
    locate = locate or toolpath.find_tool
    warnings: List[str] = []
    stage = "transcribing"

    class _Quiet:
        def progress(self, *a, **k):
            return None
    emitter = progress or _Quiet()

    def fail(reason: str) -> Result:
        track("video_ingest_failed", {"reason": reason, "stage": stage})
        return Result("failed", kind=KIND, error=reason, warnings=warnings)

    if role == "baseline":
        return Result("failed", kind=KIND, error="not_implemented")
    video = os.path.abspath(os.path.expanduser(str(video_path)))
    if not os.path.isfile(video):
        return fail("not_found")
    ffmpeg, ffprobe = locate("ffmpeg"), locate("ffprobe")
    if not ffmpeg or not ffprobe:
        return fail("tool_missing")
    model = (settings or {}).get("transcribe_model") or DEFAULTS["transcribe_model"]
    try:
        # Before any sound is touched: a cloud engine would send the voice away.
        tr.check_local_model(model)
    except tr.TranscribeError as e:
        return fail(e.reason)
    if claude is None:
        claude = SubprocessClaude(executable=locate("claude") or "claude")

    work = tempfile.mkdtemp(prefix="magpie-video-")
    try:
        # -- transcribing
        emitter.progress("transcribing", "listening to the video")
        try:
            info = frames_mod.probe(video, ffprobe=ffprobe, runner=runner)
        except frames_mod.FramesError as e:
            return fail(e.reason)
        if not info.has_video:
            return fail("unsupported_content")
        segments: List[tr.Segment] = []
        source_of = "none"
        fallback = _captions_segments(captions)
        if info.has_audio:
            mw = locate("mw")
            try:
                if not mw:
                    raise tr.TranscribeError("tool_missing")
                wav = os.path.join(work, "audio.wav")
                tr.extract_audio(video, wav, ffmpeg=ffmpeg, runner=runner)
                segments = tr.run_mw(wav, model, os.path.join(work, "transcript.srt"),
                                     mw=mw, runner=runner)
                source_of = "mw"
                if not segments:
                    warnings.append("no_speech")
            except tr.TranscribeError as e:
                if e.reason == "transcribe_model_not_local":
                    return fail(e.reason)
                if not fallback:
                    return fail(e.reason)
        else:
            if not fallback:
                warnings.append("no_audio")
        if source_of != "mw" and fallback:
            segments, source_of = fallback, "captions"
            warnings.append("transcript_from_captions")

        # -- cutting_frames
        stage = "cutting_frames"
        emitter.progress("cutting_frames", "picking out the key frames")
        frames_dir = os.path.join(work, "frames")
        try:
            frame_list, cut_count = frames_mod.cut_frames(video, frames_dir, ffmpeg=ffmpeg, runner=runner,
                                                          duration=info.duration)
        except frames_mod.FramesError as e:
            return fail(e.reason)
        times = {f.name: f.t for f in frame_list}
        cap = frames_mod.frame_cap(info.duration if info.duration > 0 else (frame_list[-1].t if frame_list else 0))
        if cut_count > len(frame_list):
            warnings.append("frames_thinned")
        # -- every picture is read and its slide written down, before anything else uses them
        slide_read = understand_mod.SlideRead([], 0, [], [], reader="none")
        if frame_list:
            stage = "understanding"
            reader = ocr if ocr is not None else slide_ocr.VisionReader()
            try:
                slide_read = understand_mod.read_slides([(f.name, f.t) for f in frame_list], frames_dir,
                                                        segments, claude=claude, progress=emitter, ocr=reader)
            except understand_mod.UnderstandError as e:
                return fail(e.reason)
            warnings.extend(w for w in slide_read.warnings if w not in warnings)
        slides = tuple(slide_read.entries)
        # The Mac's record counts even when every picture had no words (a podcast).
        record_made = slide_read.reader == "ocr" or bool(slides)
        if reuse_note:
            if on_prepared:
                on_prepared(Prepared(segments, frame_list, frames_dir, info.duration, slides,
                                     tuple(slide_read.blank), slide_read.reader), reuse_note)
            emitter.progress("done", str(reuse_note))
            return Result("ok", note_path=str(reuse_note), kind=KIND, warnings=warnings,
                          title=kb_index.read_note(reuse_note).title)

        # -- understanding
        stage = "understanding"
        # With a slide record the final pass reads that record and opens only the record's look
        # list (diagram-like or text-poor pictures, at most LOOK_FRAMES); without one (every batch
        # failed) it opens at most LOOK_FRAMES pictures itself.
        offered_frames = frame_list if record_made else frames_mod.look_frames(frame_list)
        offered = [(f.name, tr.fmt_time(f.t)) for f in offered_frames]
        look_count = (len(understand_mod.look_names(offered, slide_read.look)) if record_made
                      else len(offered))
        emitter.progress("understanding", "reading the words and looking at %d frames" % len(offered))
        meta = {"title": metadata.get("title") or Path(video).stem,
                "channel": metadata.get("channel"), "published": metadata.get("published"),
                "duration": tr.fmt_time(info.duration) if info.duration else None}
        try:
            # Captions that were not the words themselves ride along as background only.
            after = _captions_block(captions) if source_of == "mw" else ""
            context, chunk_count, more = _context(segments, claude, description, emitter, after)
            warnings.extend(more)
            u = understand_mod.understand_video(
                context, meta, offered, frames_dir, claude=claude, slides=slides if record_made else None,
                known_names=entities.known_names(kb_dir),
                baseline_text=entities.read_baseline(kb_dir), blank=slide_read.blank,
                repeats=slide_read.repeats, chrome=slide_read.chrome, look=slide_read.look)
        except understand_mod.UnderstandError as e:
            return fail(e.reason)
        warnings.extend(w for w in u.warnings if w not in warnings)

        # -- filing
        stage = "filing"
        emitter.progress("filing", "writing the note")
        hours = info.duration >= 3600
        observations = [(tr.fmt_time(times[f], hours), f, text) for f, text in u.visual_notes]
        # Every cut frame goes into the note as it was cut: no second, smaller copy.
        made = [f.name for f in frame_list if os.path.isfile(os.path.join(frames_dir, f.name))]
        duration_text = ""
        if info.duration:
            duration_text = tr.fmt_time(info.duration, hours)
        elif metadata.get("duration"):
            duration_text = str(metadata["duration"])
        block = kb.VideoBlock(
            duration=duration_text, observations=observations,
            thumbs={n: os.path.join(frames_dir, n) for n in made},
            frames=[(tr.fmt_time(f.t, hours), f.name) for f in frame_list if f.name in set(made)],
            transcript=tr.render_transcript(segments) if segments else None,
            slides=understand_mod.render_slide_record(slides, hours, chrome=slide_read.chrome) or None)
        source = str(metadata.get("source") or "file://" + video)
        details = ["Source: %s" % source]
        if metadata.get("channel"):
            details.append("Channel: %s" % metadata["channel"])
        if metadata.get("published"):
            details.append("Published: %s" % metadata["published"])
        if duration_text:
            details.append("Duration: %s" % duration_text)
        details.extend(str(d) for d in (extra_details or []))
        details.append("Looked at %d of %d key frames (%d cut, cap %d), %d described"
                       % (len(offered), len(frame_list), cut_count, cap, len(observations)))
        details.append("Slides written down: %d of %d pictures (%d with no text, %d repeats), read %s"
                       % (len(slides), len(frame_list), len(slide_read.blank), len(slide_read.repeats),
                          READ_BY.get(slide_read.reader, READ_BY["none"])))
        details.append("Words from: %s" % {"mw": "local transcription", "captions": "the video's captions",
                                           "none": "nothing (no spoken words found)"}[source_of])
        if chunk_count > 1:
            details.append("Long talk read in %d pieces" % chunk_count)
        for w in warnings:
            if w == "frames_thinned":
                details.append("Note: %s" % (WARNING_WORDS[w] % cap))
            elif w in WARNING_WORDS:
                details.append("Note: %s" % WARNING_WORDS[w])
        try:
            note = kb.Note(title=u.title, source=source, kind=KIND,
                           ingested=today or date.today(), topics=u.topics, summary=u.summary,
                           why_it_matters=u.why_it_matters, key_points=u.key_points,
                           sections=u.sections, takeaways=u.takeaways, caveats=u.caveats,
                           source_details=details, video=block,
                           extra_front_matter=extra_front_matter,
                           summary_line=u.summary_line, vendors=u.vendors, models=u.models,
                           tools=u.tools, tags=u.tags, baseline_relation=u.baseline_relation,
                           baseline_note=u.baseline_note)
            path = kb.write_note(kb_dir, note)
        except (OSError, ValueError):
            return fail("kb_write_failed")
        if on_prepared:
            on_prepared(Prepared(segments, frame_list, frames_dir, info.duration, slides,
                                 tuple(slide_read.blank), slide_read.reader), str(path))
    except Exception:
        track("video_ingest_failed", {"reason": "internal", "stage": stage})
        raise
    finally:
        shutil.rmtree(work, ignore_errors=True)

    emitter.progress("done", str(path))
    track("video_ingested", {
        "duration_s": int(round(info.duration)), "elapsed_ms": int((time.time() - started) * 1000),
        "frames_count": len(frame_list), "frames_cut": cut_count, "frame_cap": cap,
        "slide_calls": slide_read.calls, "slides_missing": len(slide_read.missing),
        "slides_truncated": "slides_truncated" in warnings, "visual_notes_count": len(observations),
        "thumbnails_count": len(made), "transcript_chunks": chunk_count,
        "transcript_source": source_of, "truncated": "transcript_truncated" in warnings,
        "slide_reader": slide_read.reader, "ocr_unavailable": slide_read.ocr_reason or "none",
        "ocr_ms": slide_read.ocr_ms, "slides_blank": len(slide_read.blank),
        "slides_collapsed": len(slide_read.repeats), "look_frames": look_count})
    track("note_enriched", {
        "kind": KIND, "vendors_count": len(u.vendors), "models_count": len(u.models),
        "tools_count": len(u.tools), "tags_count": len(u.tags),
        "summary_line_from": u.summary_line_from,
        "baseline_relation": u.baseline_relation or "none",
        "source_saved": block.transcript is not None})
    return Result("ok", note_path=str(path), title=u.title, kind=KIND, warnings=warnings)
