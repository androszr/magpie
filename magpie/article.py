"""Article ingest: fetch, extract, understand, file. Every step is a seam."""
from __future__ import annotations

import os
import shutil
import tempfile
import time
from datetime import date
from typing import Callable, List, Optional, Tuple
from urllib.parse import urldefrag

from magpie import extract as extract_mod
from magpie import fetch as fetch_mod
from magpie import entities, kb, links, mdsafe, media_input, page_audio, toolpath, tools
from magpie import transcribe as tr, understand as understand_mod
from magpie.analytics import track
from magpie.claude import SubprocessClaude
from magpie.progress import Emitter, Result
from magpie.settings import DEFAULTS

KIND = "article"
AUDIO_HEADING = ("Transcript of the audio this page carries (transcribed on this Mac; "
                 "the spoken episode, often fuller than the text above)")
AUDIO_WORDS = {
    "no_speech": "found on the page, but no speech was heard in it",
    "fetch_failed": "found on the page, but it could not be downloaded",
    "too_large": "found on the page, but the file is larger than Magpie downloads",
    "transcribe_failed": "found on the page, but transcribing it failed",
    "tool_missing": "found on the page, but ffmpeg or MacWhisper's mw is missing",
    "model_not_local": "found on the page, but the transcription model is not a local one",
}


def _duration_bucket(seconds: float) -> str:
    if seconds <= 0:
        return "none"
    if seconds < 300:
        return "lt5m"
    if seconds < 1200:
        return "5to20m"
    if seconds < 3600:
        return "20to60m"
    return "gt60m"


def transcribe_page_audio(audio_url: str, settings, emitter, *, media_fetcher: Callable,
                          runner: Callable, locate: Callable) -> Tuple[List[tr.Segment], str]:
    """(segments, outcome): download the page's own audio and transcribe it locally.
    Never raises for an ordinary failure: the article is still filed from its text."""
    model = (settings or {}).get("transcribe_model") or DEFAULTS["transcribe_model"]
    try:
        tr.check_local_model(model)  # before any sound is touched
    except tr.TranscribeError:
        return [], "model_not_local"
    ffmpeg, mw = locate("ffmpeg"), locate("mw")
    if not ffmpeg or not mw:
        return [], "tool_missing"
    work = tempfile.mkdtemp(prefix="magpie-audio-")
    try:
        emitter.progress("extracting", "downloading the audio on the page")
        media = os.path.join(work, "episode.media")
        try:
            media_fetcher(audio_url, media)
        except fetch_mod.FetchError as e:
            return [], "too_large" if e.reason == "too_large" else "fetch_failed"
        emitter.progress("extracting", "transcribing the audio on this Mac")
        wav = os.path.join(work, "audio.wav")
        try:
            tr.extract_audio(media, wav, ffmpeg=ffmpeg, runner=runner,
                             guard=media_input.audio_guard_args())
            segments = tr.run_mw(wav, model, os.path.join(work, "transcript.srt"), mw=mw,
                                 runner=runner)
        except tr.TranscribeError:
            return [], "transcribe_failed"
        return segments, ("transcribed" if segments else "no_speech")
    finally:
        shutil.rmtree(work, ignore_errors=True)


def _bucket(chars: int) -> str:
    if chars < 5_000:
        return "lt5k"
    if chars < 20_000:
        return "5k_20k"
    if chars < 100_000:
        return "20k_100k"
    if chars <= 300_000:
        return "100k_300k"
    return "gt300k"


def ingest_article(source: str, kb_dir, role: str, emitter: Emitter, settings, *,
                   fetcher: Optional[Callable] = None, extractor: Optional[Callable] = None,
                   claude=None, today: Optional[date] = None,
                   media_fetcher: Optional[Callable] = None, runner: Optional[Callable] = None,
                   locate: Optional[Callable] = None) -> Result:
    started = time.time()
    warnings: List[str] = []
    stage = "fetching"

    def fail(reason: str) -> Result:
        track("article_ingest_failed", {
            "reason": reason, "stage": stage,
            "duration_ms": int((time.time() - started) * 1000)})
        return Result("failed", kind=KIND, error=reason, warnings=warnings)

    if role == "baseline":
        return Result("failed", kind=KIND, error="not_implemented")
    fetcher = fetcher or fetch_mod.fetch_page
    extractor = extractor or extract_mod.extract
    if claude is None:
        claude = SubprocessClaude(executable=toolpath.find_tool("claude") or "claude")

    emitter.progress("fetching", "downloading the page")
    try:
        page = fetcher(source)
    except fetch_mod.FetchError as e:
        return fail(e.reason)

    stage = "extracting"
    emitter.progress("extracting", "pulling out the article text")
    try:
        got = extractor(page.html, page.url_final)
    except extract_mod.ExtractError as e:
        return fail(e.reason)
    warnings.extend(got.warnings)

    # A page that carries its own audio (a podcast episode): its words join the text.
    segments: List[tr.Segment] = []
    audio_outcome = ""
    audio_url = page_audio.find_audio(page.html, page.url_final)
    if audio_url:
        segments, audio_outcome = transcribe_page_audio(
            audio_url, settings, emitter, media_fetcher=media_fetcher or fetch_mod.fetch_media,
            runner=runner or tools.quiet_runner, locate=locate or toolpath.find_tool)
        spoken = segments[-1].end if segments else 0.0
        track("article_audio", {"outcome": audio_outcome,
                                "duration_bucket": _duration_bucket(spoken)})
        if audio_outcome != "transcribed":
            warnings.append("audio_not_transcribed")
    rendered = tr.render_transcript(segments) if segments else ""
    body = got.text + ("\n\n%s:\n%s" % (AUDIO_HEADING, rendered) if rendered else "")

    stage = "understanding"
    text, truncated, total = understand_mod.fit_text(body)
    if truncated:
        warnings.append("text_truncated")
        emitter.progress("understanding", "article is long: reading the first %d of %d characters"
                         % (len(text), total))
    else:
        emitter.progress("understanding", "reading the whole article (%d characters)" % total)
    meta = {"title": got.title, "author": got.author, "published": got.published,
            "site": got.site}
    try:
        u = understand_mod.understand(
            text, meta, kind=KIND, claude=claude,
            known_names=entities.known_names(kb_dir), baseline_text=entities.read_baseline(kb_dir))
    except understand_mod.UnderstandError as e:
        return fail(e.reason)
    warnings.extend(u.warnings)

    stage = "filing"
    emitter.progress("filing", "writing the note")
    final_s = links.scrub_url(urldefrag(page.url_final)[0])
    final = final_s.url
    details = ["Link: %s" % final]
    requested_s = links.scrub_url(urldefrag(fetch_mod.wire_url(source))[0])
    if requested_s.url != final:
        details.append("Requested link: %s" % requested_s.url)
    if got.site:
        details.append("Site: %s" % got.site)
    if got.author:
        details.append("Author: %s" % got.author)
    if got.published:
        details.append("Published: %s" % got.published)
    details.append("Extractor: %s" % got.extractor)
    if audio_outcome == "transcribed":
        details.append("Audio: transcribed on this Mac (%s of speech); the transcript is in the "
                       "source text" % tr.fmt_time(segments[-1].end))
    elif audio_outcome:
        details.append("Audio: %s" % AUDIO_WORDS.get(audio_outcome, "found on the page, not transcribed"))
    if truncated:
        details.append("Read the first %d of %d characters (article longer than the reading limit)"
                       % (len(text), total))
    else:
        details.append("Read all %d characters" % total)
    try:
        note = kb.Note(title=u.title, source=final, kind=KIND,
                       ingested=today or date.today(), topics=u.topics, summary=u.summary,
                       why_it_matters=u.why_it_matters, key_points=u.key_points,
                       sections=u.sections, takeaways=u.takeaways, caveats=u.caveats,
                       source_details=details, summary_line=u.summary_line, vendors=u.vendors,
                       models=u.models, tools=u.tools, tags=u.tags,
                       baseline_relation=u.baseline_relation, baseline_note=u.baseline_note)
        full_text = got.text
        title = u.title

        def source_file(stem: str) -> str:
            out = ("# Source text: %s\n\n[Back to the note](%s.md)\n\n%s\n"
                   % (mdsafe.escape(title), stem, mdsafe.escape(full_text)))
            if rendered:
                out += "\n## Audio transcript\n\n%s\n" % mdsafe.escape_transcript(rendered)
            return out

        saved: List[str] = []
        path = kb.write_note(kb_dir, note, side_files={kb.SOURCE_SUFFIX: source_file},
                             warnings=saved)
        warnings.extend(w for w in saved if w not in warnings)
    except (OSError, ValueError):
        return fail("kb_write_failed")

    emitter.progress("done", str(path))
    # The requested link counts only when it is a different link from the final one.
    same = requested_s.url == final
    secrets_n = final_s.secrets_removed + (0 if same else requested_s.secrets_removed)
    tracking_n = final_s.tracking_removed + (0 if same else requested_s.tracking_removed)
    if secrets_n + tracking_n > 0:
        track("link_cleaned", {"kind": KIND, "secrets_removed": secrets_n,
                               "tracking_removed": tracking_n})
    track("article_ingested", {
        "duration_ms": int((time.time() - started) * 1000),
        "text_chars_bucket": _bucket(total), "extractor": got.extractor,
        "truncated": truncated, "topics_count": len(u.topics),
        "key_points_count": len(u.key_points), "sections_count": len(u.sections),
        "claude_retried": "claude_retried" in u.warnings})
    track("note_enriched", {
        "kind": KIND, "vendors_count": len(u.vendors), "models_count": len(u.models),
        "tools_count": len(u.tools), "tags_count": len(u.tags),
        "summary_line_from": u.summary_line_from,
        "baseline_relation": u.baseline_relation or "none",
        "source_saved": "source_text_not_saved" not in warnings})
    return Result("ok", note_path=str(path), title=u.title, kind=KIND, warnings=warnings)
