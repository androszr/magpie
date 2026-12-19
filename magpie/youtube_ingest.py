"""One YouTube link in, one note out.

Clean the address, answer a video already filed straight away, otherwise fetch
the video signed in as the person (magpie.youtube) and hand it, with its title,
channel, chapters, description and captions, to the local-video pipeline
(magpie.video). When YouTube refuses the download, file a note written from the
captions and description only, and say so at its top. Nothing downloaded is kept
and nothing about the sign-in is ever copied into a note, a message or the log:
only the reason enum and its plain sentence leave magpie.youtube.
"""
from __future__ import annotations

import contextlib
import fcntl
import html
import json
import os
import re
import shutil
import tempfile
import time
import urllib.parse
from datetime import date
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

from magpie import fetch, kb, prompts, toolpath, tools, understand, video, youtube
from magpie import transcribe as tr
from magpie import settings as settings_mod
from magpie import topics as topics_mod
from magpie import ytdlp_update
from magpie.analytics import track
from magpie.claude import ClaudeError, SubprocessClaude, extract_json
from magpie.progress import Result

KIND = "video"
YOUTUBE_HOSTS = ("youtube.com", "www.youtube.com", "m.youtube.com", "music.youtube.com",
                 "youtu.be", "youtube-nocookie.com", "www.youtube-nocookie.com")
CAPTIONS_MAX = 60_000
DESCRIPTION_MAX = 5_000

OEMBED_URL = "https://www.youtube.com/oembed?format=json&url="
TITLE_MAX = 300

# Test seams (runner, locate, claude, updater, download, today, title_lookup); empty in real use.
SEAMS: Dict[str, Any] = {}

REFUSAL_SENTENCES: Dict[str, str] = {
    "bot_check": "YouTube asked for proof that this is not a robot, even with your signed-in {browser}.",
    "sign_in_required": "YouTube wants an account that may watch this video (age limit, members only or private); your signed-in {browser} was not enough.",
    "po_token": "YouTube did not accept the download without a proof token.",
    "rate_limited": "YouTube said there were too many requests; try again later.",
    "cookies_unreadable": "Magpie could not read your YouTube sign-in from {browser} (macOS may need to allow access).",
    "network": "The connection to YouTube failed.",
    "unavailable": "YouTube says this video is unavailable.",
    "busy": "Too many downloads were already running.",
    "tool_missing": "The video downloader is not installed (run bin/magpie doctor).",
    "not_a_video": "This link is not one YouTube video.",
    "unknown": "YouTube refused the download and did not say why.",
}
GENERIC_REFUSAL = "YouTube refused the download."
UNKNOWN = "unknown"


class NotAVideoLink(ValueError):
    pass


def is_youtube_url(url: Any) -> bool:
    try:
        parts = urllib.parse.urlsplit(str(url).strip())
    except ValueError:
        return False
    return parts.scheme in ("http", "https") and (parts.hostname or "").lower() in YOUTUBE_HOSTS


def canonical_youtube_url(url: Any) -> Tuple[str, str]:
    """(video id, the one clean address). NotAVideoLink for anything but one video."""
    vid = youtube.parse_video_id(url)
    if vid is None:
        raise NotAVideoLink("not one YouTube video")
    return vid, youtube.canonical_url(vid)


def format_duration(seconds: Any) -> str:
    if isinstance(seconds, bool) or not isinstance(seconds, (int, float)) or seconds < 0:
        return UNKNOWN
    total = int(seconds)
    h, rest = divmod(total, 3600)
    m, s = divmod(rest, 60)
    return "%d:%02d:%02d" % (h, m, s) if h else "%d:%02d" % (m, s)


def refusal_sentence(reason: Any, browser: Optional[str] = None) -> str:
    return REFUSAL_SENTENCES.get(str(reason), GENERIC_REFUSAL).replace("{browser}", browser or "browser")


_TAG = re.compile(r"<[^>]*>")


def clean_title(value: Any) -> Optional[str]:
    """One line of at most TITLE_MAX characters, or None."""
    if not isinstance(value, str):
        return None
    text = " ".join(value.split())[:TITLE_MAX].strip()
    return text or None


def oembed_title(canon: str) -> Optional[str]:
    """The video's title from YouTube's public oEmbed answer, or None on any failure.

    One small signed-out request through the guarded fetch (no cookies, 5 s reads,
    64 KB cap), so the app can name a link long before the download is done.
    """
    try:
        page = fetch.fetch_page(OEMBED_URL + urllib.parse.quote(canon, safe=""), timeout=5,
                                max_bytes=65_536, accept=("application/json",))
        data = json.loads(page.html)
    except (fetch.FetchError, ValueError):
        return None
    return clean_title(data.get("title")) if isinstance(data, dict) else None


def _announce_title(emitter, title: Optional[str]) -> bool:
    say = getattr(emitter, "title", None)
    if not title or not callable(say):
        return False
    say(title)
    return True


def captions_to_text(vtt: Any) -> str:
    """Plain words from WebVTT/SRT text: no timings, tags or rolling repeats."""
    if not isinstance(vtt, str):
        return ""
    kept: List[str] = []
    for raw in vtt.splitlines():
        line = raw.strip()
        low = line.lower()
        if (not line or "-->" in line or low.startswith(("webvtt", "kind:", "language:", "note"))):
            continue
        line = " ".join(html.unescape(_TAG.sub("", line)).split())
        if line and line not in kept[-3:]:
            kept.append(line)
    return " ".join(kept)


def caption_segments(vtt: Any) -> List[tr.Segment]:
    """Timed segments from WebVTT/SRT text, each line kept once (YouTube's rolling
    auto-captions repeat the previous cue's line), so a captions fallback keeps its timings."""
    if not isinstance(vtt, str):
        return []
    segs: List[tr.Segment] = []
    recent: List[str] = []
    cur: Optional[list] = None

    def close():
        if cur is not None and cur[2]:
            segs.append(tr.Segment(cur[0], cur[1], " ".join(cur[2])))

    for raw in vtt.replace("\r\n", "\n").replace("\r", "\n").lstrip("\ufeff").split("\n"):
        line = raw.strip()
        m = tr._TS.search(line)
        if m:
            close()
            g = m.groups()
            cur = [tr._secs(g[0], g[1], g[2], g[3]), tr._secs(g[4], g[5], g[6], g[7]), []]
            continue
        if not line:
            close()
            cur = None
            continue
        if cur is None:
            continue
        text = " ".join(html.unescape(_TAG.sub("", line)).split())
        if text and text not in recent[-3:]:
            recent.append(text)
            cur[2].append(text)
    close()
    return segs


def _cap(text: str, limit: int) -> Tuple[str, bool]:
    return (text[:limit], True) if len(text) > limit else (text, False)


def _duration_bucket(seconds: Any) -> str:
    if isinstance(seconds, bool) or not isinstance(seconds, (int, float)):
        return UNKNOWN
    if seconds < 300:
        return "lt5m"
    if seconds < 1200:
        return "5to20m"
    if seconds < 3600:
        return "20to60m"
    return "gt60m"


@contextlib.contextmanager
def _id_lock(lock_dir: Path, video_id: str):
    """One run per video id at a time, so a second run of the same link finds the first's note."""
    lock_dir.mkdir(parents=True, exist_ok=True)
    path = lock_dir / ("yt-ingest-%s.lock" % video_id)
    while True:
        fh = open(str(path), "a+")
        fcntl.flock(fh.fileno(), fcntl.LOCK_EX)
        try:
            same = os.path.samestat(os.fstat(fh.fileno()), os.stat(str(path)))
        except OSError:
            same = False
        if same:
            break
        fh.close()  # the holder removed it while we waited: take the new one
    try:
        yield
    finally:
        try:
            os.unlink(str(path))
        except OSError:
            pass
        fcntl.flock(fh.fileno(), fcntl.LOCK_UN)
        fh.close()


def _upload_date(info: Dict[str, Any]) -> Optional[str]:
    raw = str(info.get("upload_date") or "")
    if re.match(r"^\d{8}$", raw):
        return "%s-%s-%s" % (raw[:4], raw[4:6], raw[6:])
    return None


def _chapters(info: Dict[str, Any]) -> List[Tuple[str, str]]:
    out = []
    for c in info.get("chapters") if isinstance(info.get("chapters"), list) else []:
        if isinstance(c, dict) and isinstance(c.get("title"), str):
            start = c.get("start_time", c.get("start"))
            out.append((format_duration(start), " ".join(c["title"].split())))
    return out


def _channel(info: Dict[str, Any]) -> str:
    return str(info.get("channel") or info.get("uploader") or UNKNOWN)


def _front(vid: str, info: Dict[str, Any], read: bool) -> Dict[str, Any]:
    secs = info.get("duration")
    ok = isinstance(secs, (int, float)) and not isinstance(secs, bool) and secs >= 0
    extra: Dict[str, Any] = {"youtube_id": vid, "channel": _channel(info),
                             "duration": format_duration(secs if ok else None)}
    if ok:
        extra["duration_seconds"] = int(secs)
    if _upload_date(info):
        extra["upload_date"] = _upload_date(info)
    extra["video_read"] = read
    return extra


def _details(info: Dict[str, Any]) -> List[str]:
    return ["Chapter %s \u2014 %s" % (t, title) for t, title in _chapters(info)]


def _read_text(path: Any) -> str:
    if not path:
        return ""
    try:
        return Path(str(path)).read_text(encoding="utf-8", errors="replace")
    except OSError:
        return ""


_WARNING_TEXT = {
    "ytdlp_update_failed": "Couldn't refresh the video downloader this week; used the installed version.",
    "cookies_not_read": "Magpie could not read your YouTube sign-in from %s, so the download ran signed out (ads, no Premium formats).",
    "cookies_stale": "Your YouTube sign-in in %s looks out of date; open YouTube there and sign in again.",
    "captions_refused": "YouTube refused the captions, so the video was fetched without them and its words were transcribed on this Mac.",
    "browser_setting_invalid": "The browser setting was not one Magpie knows; it used chrome.",
}


def _warnings_from(dl, browser: str) -> List[str]:
    out = []
    for code in dl.warnings:
        text = _WARNING_TEXT.get(code)
        if text:
            out.append(text % browser if "%s" in text else text)
    return out


def _stage_of(reason: Optional[str]) -> str:
    return {"transcribe_failed": "transcribing", "transcribe_model_not_local": "transcribing",
            "frames_failed": "cutting_frames", "claude_failed": "understanding",
            "invalid_claude_output": "understanding", "kb_write_failed": "filing"}.get(reason or "", "downloading")


def ingest_youtube(url: str, kb_dir, emitter, settings, *, role: str = "note",
                   runner=None, locate=None, claude=None, updater=None, download=None,
                   lock_dir=None, today: Optional[date] = None) -> Result:
    started = time.time()
    runner = runner or SEAMS.get("runner") or tools.quiet_runner
    locate = locate or SEAMS.get("locate") or toolpath.find_tool
    claude = claude or SEAMS.get("claude")
    download = download or SEAMS.get("download") or youtube.download
    today = today or SEAMS.get("today") or date.today()
    settings = settings if isinstance(settings, dict) else settings_mod.load()[0]
    state = {"stage": "queued", "updated": False, "title_source": "none"}
    warnings: List[str] = []

    def elapsed() -> int:
        return int((time.time() - started) * 1000)

    def fail(reason: str, stage: Optional[str] = None) -> Result:
        track("youtube_ingest_failed", {"reason": reason, "stage": stage or state["stage"],
                                        "elapsed_ms": elapsed()})
        return Result("failed", kind=KIND, error=reason, warnings=warnings)

    if role == "baseline":
        return Result("failed", kind=KIND, error="not_implemented")
    try:
        vid, canon = canonical_youtube_url(url)
    except NotAVideoLink:
        return fail("not_a_youtube_video")
    browser = youtube.normalize_browser(settings.get("browser", youtube.DEFAULT_BROWSER))[0]
    locks = Path(lock_dir) if lock_dir else settings_mod.settings_path().parent / "locks"

    def finish(path, title, outcome, reason, info, had_captions) -> Result:
        track("youtube_ingest_finished", {
            "outcome": outcome, "refusal_reason": reason or "none",
            "duration_bucket": _duration_bucket(info.get("duration")),
            "had_captions": had_captions, "tools_updated": state["updated"],
            "title_source": state["title_source"], "elapsed_ms": elapsed()})
        return Result("ok", note_path=str(path), title=title, kind=KIND, warnings=warnings)

    try:
        with _id_lock(locks, vid):
            found = kb.find_note_by_youtube_id(kb_dir, vid)
            if found:
                path, front = found
                text = "Already in your knowledge base (filed %s) \u2014 showing that note; nothing was downloaded." \
                    % (front.get("ingested") or "earlier")
                if front.get("video_read") == "false":
                    text += " That note was written from captions only."
                warnings.append(text)
                emitter.progress("done", str(path))
                return finish(path, str(front.get("title") or "") or None, "duplicate", None, {}, False)

            def track_update(st, loc):
                outcome = ytdlp_update.maybe_update(st, tools.quiet_runner, loc, today,
                                                    ytdlp_update.default_save)
                state["updated"] = bool(outcome.ran and outcome.ok)
                return outcome.warning

            work = tempfile.mkdtemp(prefix="magpie-yt-")
            try:
                state["stage"] = "updating_tools"
                emitter.progress("updating_tools", "checking the video downloader")
                lookup = SEAMS.get("title_lookup") or oembed_title
                if _announce_title(emitter, clean_title(lookup(canon))):
                    state["title_source"] = "oembed"
                state["stage"] = "downloading"
                emitter.progress("downloading", "fetching the video")
                dl = download(canon, work, settings=settings, runner=runner, locate=locate,
                              updater=updater or SEAMS.get("updater") or track_update)
                warnings.extend(_warnings_from(dl, browser))
                info = dl.info if isinstance(dl.info, dict) else {}
                if state["title_source"] == "none" and _announce_title(emitter, clean_title(info.get("title"))):
                    state["title_source"] = "download"
                if dl.status == "failed":
                    warnings.append(refusal_sentence(dl.reason, browser))
                    return fail("tool_missing" if dl.reason == "tool_missing" else "download_refused")
                raw_captions = _read_text(dl.captions_path)
                captions = captions_to_text(raw_captions)
                description = str(info.get("description") or "").strip()
                if dl.status == "video" and dl.video_path:
                    meta = {"title": info.get("title"), "channel": _channel(info) if _channel(info) != UNKNOWN else None,
                            "published": _upload_date(info), "source": canon}
                    res = video.ingest_video(
                        str(dl.video_path), kb_dir=kb_dir, settings=settings, metadata=meta,
                        captions=caption_segments(raw_captions) or captions or None, description=description or None, role=role,
                        progress=emitter, runner=runner, claude=claude, locate=locate, today=today,
                        extra_front_matter=_front(vid, info, True), extra_details=_details(info))
                    res.warnings = warnings + [w for w in res.warnings if w not in warnings]
                    warnings[:] = res.warnings
                    if res.status != "ok":
                        return fail(res.error or "internal", _stage_of(res.error))
                    return finish(res.note_path, res.title, "full", None, info, bool(captions))
                return _fallback_note(vid, canon, kb_dir, emitter, claude, locate, info, captions,
                                      description, dl.reason or "unknown", browser, today, warnings,
                                      state, fail, finish)
            finally:
                shutil.rmtree(work, ignore_errors=True)
    except Exception:
        track("youtube_ingest_failed", {"reason": "internal", "stage": state["stage"],
                                        "elapsed_ms": elapsed()})
        raise


# AI Corporate's own "why it matters" focus in the captions-only prompt.
WHY_FOCUS_AI = (": the retail AI stack,\n  the move from a frontier model to open-source models, costs, "
                "automation, skills")


def _fallback_prompt(meta: Dict[str, Any], body: str, error: str = "") -> str:
    topics = "\n".join("  - %s" % t for t in topics_mod.active().slugs)
    head = understand.mission_text().rstrip() + "\n\n" + prompts.load("youtube-fallback.md") \
        .replace("@@WHY_FOCUS@@", understand.why_focus(WHY_FOCUS_AI)) \
        .replace("@@TOPICS@@", topics).replace("@@START@@", understand.START) \
        .replace("@@END@@", understand.END)
    lines = ["Kind: video (captions and description only)"]
    for label, key in (("Detected title", "title"), ("Channel", "channel"),
                       ("Published", "published"), ("Duration", "duration")):
        if meta.get(key):
            lines.append("%s: %s" % (label, understand._defang(" ".join(str(meta[key]).split()))))
    out = (head.rstrip() + "\n\n" + "\n".join(lines) + "\n\n" + understand.START + "\n"
           + understand._defang(body) + "\n" + understand.END + "\n")
    if error:
        out += "\nYour previous answer was not valid: %s. Reply with the JSON object only.\n" % error
    return out


def _fallback_note(vid, canon, kb_dir, emitter, claude, locate, info, captions, description,
                   reason, browser, today, warnings, state, fail, finish) -> Result:
    sentence = refusal_sentence(reason, browser)
    plain = ("The video itself could not be downloaded. %s This note was written from YouTube's "
             "captions and the video's description only \u2014 no frames were looked at and the "
             "voice was not transcribed." % sentence)
    warnings.insert(0, plain)
    if not captions and not description:
        return fail("nothing_to_read")
    caps, caps_cut = _cap(captions, CAPTIONS_MAX)
    desc, desc_cut = _cap(description, DESCRIPTION_MAX)
    parts = []
    if desc:
        parts.append("Video description (from the uploader):\n" + desc
                     + ("\n(description cut here: it was longer)" if desc_cut else ""))
    if caps:
        parts.append("YouTube captions (may be auto-generated):\n" + caps
                     + ("\n(captions cut here: they were longer)" if caps_cut else ""))
    meta = {"title": info.get("title"), "channel": _channel(info) if _channel(info) != UNKNOWN else None,
            "published": _upload_date(info),
            "duration": format_duration(info.get("duration")) if info.get("duration") else None}
    if claude is None:
        claude = SubprocessClaude(executable=locate("claude") or "claude")
    state["stage"] = "understanding"
    emitter.progress("understanding", "reading the captions and description")
    error = ""
    u = None
    for attempt in (0, 1):
        with tempfile.TemporaryDirectory(prefix="magpie-claude-") as cwd:
            try:
                res = claude.run(_fallback_prompt(meta, "\n\n".join(parts), error),
                                 timeout=understand.CLAUDE_TIMEOUT, cwd=cwd, no_tools=True)
            except ClaudeError:
                return fail("claude_failed")
        try:
            u = understand._validate(extract_json(res.text), meta)
            break
        except (ClaudeError, ValueError) as e:
            error = "unreadable JSON" if isinstance(e, ClaudeError) else str(e)
            if attempt == 0:
                warnings.append("claude_retried")
    if u is None:
        return fail("invalid_claude_output")
    warnings.extend(w for w in u.warnings if w not in warnings)

    state["stage"] = "filing"
    emitter.progress("filing", "writing the note")
    details = ["Source: %s" % canon, "Channel: %s" % _channel(info)]
    if _upload_date(info):
        details.append("Upload date: %s" % _upload_date(info))
    details.append("Duration: %s" % format_duration(info.get("duration")))
    details += _details(info)
    details.append("Written from: YouTube's captions and the video's description only")
    banner = "> **The video itself could not be downloaded.** %s This note was written from " \
             "YouTube's captions and the video's description only \u2014 no frames were looked at " \
             "and the voice was not transcribed." % sentence
    try:
        note = kb.Note(title=u.title, source=canon, kind=KIND, ingested=today, topics=u.topics,
                       summary=u.summary, why_it_matters=u.why_it_matters, key_points=u.key_points,
                       sections=u.sections, takeaways=u.takeaways, caveats=u.caveats,
                       source_details=details, extra_front_matter=_front(vid, info, False),
                       banner=banner, summary_line=u.summary_line, vendors=u.vendors,
                       models=u.models, tools=u.tools, tags=u.tags)
        path = kb.write_note(kb_dir, note)
    except (OSError, ValueError):
        return fail("kb_write_failed")
    emitter.progress("done", str(path))
    return finish(path, u.title, "captions_fallback", reason, info, bool(captions))
