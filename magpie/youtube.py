"""Download one YouTube video as the person's signed-in account, or fall back to captions.

yt-dlp reads the sign-in straight from the browser (`--cookies-from-browser`);
Magpie never exports, stores, logs or prints a cookie. yt-dlp is a subprocess run
through magpie.tools; this module imports no network code.
"""
from __future__ import annotations

import contextlib
import fcntl
import json
import os
import re
import shutil
import tempfile
import time
import urllib.parse
from dataclasses import dataclass, field
from datetime import date
from enum import Enum
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional

from magpie import settings as settings_mod
from magpie import tools as tools_mod
from magpie import toolpath
from magpie import ytdlp_update
from magpie.analytics import track

START_GAP_S = 3.0
SLOT_WAIT_S = 1800
POLL_S = 2.0
RUN_TIMEOUT_S = 2 * 60 * 60
BROWSERS = ("firefox", "chrome", "safari")
DEFAULT_BROWSER = "chrome"

_ID_RE = re.compile(r"^[A-Za-z0-9_-]{11}$")
_HOSTS = {"youtube.com", "www.youtube.com", "m.youtube.com", "music.youtube.com",
          "www.youtube-nocookie.com", "youtube-nocookie.com"}
_PATH_PREFIXES = ("shorts", "live", "embed", "v")

INFO_ALLOWLIST = ("id", "title", "channel", "channel_id", "uploader", "description",
                  "chapters", "duration", "upload_date", "webpage_url", "tags",
                  "categories", "language", "format_id", "format_note", "height",
                  "width", "fps", "vcodec", "acodec")
_VIDEO_EXTS = ("mp4", "mkv", "webm", "mov", "m4v")


class Reason(str, Enum):
    bot_check = "bot_check"
    sign_in_required = "sign_in_required"
    po_token = "po_token"
    rate_limited = "rate_limited"
    cookies_unreadable = "cookies_unreadable"
    network = "network"
    unavailable = "unavailable"
    busy = "busy"
    tool_missing = "tool_missing"
    not_a_video = "not_a_video"
    unknown = "unknown"


_FALLBACK_REASONS = (Reason.bot_check, Reason.sign_in_required, Reason.po_token,
                     Reason.rate_limited, Reason.network, Reason.cookies_unreadable)

_PATTERNS = (
    (Reason.bot_check, ("confirm you're not a bot", "confirm you are not a bot")),
    (Reason.sign_in_required, ("sign in to confirm your age", "private video",
                               "members-only", "join this channel",
                               "requires authentication")),
    (Reason.po_token, ("po token", "po_token", "gvs po")),
    (Reason.rate_limited, ("http error 429", "too many requests")),
    (Reason.cookies_unreadable, ("failed to decrypt", "keyring", "keychain",
                                 "operation not permitted")),
    (Reason.network, ("unable to download webpage", "timed out", "connection reset",
                      "nodename nor servname", "temporary failure in name resolution")),
    (Reason.unavailable, ("video unavailable", "has been removed")),
)
_COOKIE_DB = re.compile(r"could not find .* cookies database")


class SlotBusy(Exception):
    pass


# ---------------------------------------------------------------- URL parsing

def canonical_url(video_id: str) -> str:
    return "https://www.youtube.com/watch?v=%s" % video_id


def parse_video_id(text: Any) -> Optional[str]:
    """The one video id in a YouTube link, or None when it is not one video."""
    if not isinstance(text, str):
        return None
    raw = text.strip()
    if not raw or any(c.isspace() for c in raw):
        return None
    if "://" not in raw:
        raw = "https://" + raw
    try:
        parts = urllib.parse.urlsplit(raw)
        host = (parts.hostname or "").lower()
    except ValueError:
        return None
    segs = [s for s in parts.path.split("/") if s]
    cand = None
    if host == "youtu.be":
        cand = segs[0] if segs else None
    elif host in _HOSTS:
        if segs == ["watch"]:
            values = urllib.parse.parse_qs(parts.query).get("v") or []
            cand = values[0] if values else None
        elif len(segs) >= 2 and segs[0] in _PATH_PREFIXES:
            cand = segs[1]
    if cand and _ID_RE.match(cand):
        return cand
    return None


def _video_id_from(text: Any) -> Optional[str]:
    vid = parse_video_id(text)
    if vid is None and isinstance(text, str) and _ID_RE.match(text.strip()):
        return text.strip()
    return vid


# ---------------------------------------------------------- scrub and classify

_SECRET_LINE = ("cookie", "authorization", "sapisid", "__secure-", "login_info",
                "po_token", "pot=", "visitor_data", "x-goog")
_LONG_TOKEN = re.compile(r"[A-Za-z0-9_\-+/=%]{32,}")
_EXTRACTED = re.compile(r"Extracted (\d+) cookies from", re.IGNORECASE)


def scrub(text: str) -> str:
    kept = []
    for line in (text or "").splitlines():
        low = line.lower()
        if any(k in low for k in _SECRET_LINE):
            continue
        kept.append(_LONG_TOKEN.sub("[redacted]", line))
    return "\n".join(kept[-40:])


def captions_refused(text: str) -> bool:
    """YouTube answered the subtitle request (only) with 429: the video itself may still come."""
    # One line must name both: a "subtitle" line and a 429 elsewhere is not a caption refusal.
    for line in (text or "").lower().splitlines():
        if "subtitle" in line and ("http error 429" in line or "too many requests" in line):
            return True
    return False


def classify(stderr_text: str) -> Reason:
    low = (stderr_text or "").lower()
    for reason, needles in _PATTERNS:
        if reason is Reason.cookies_unreadable and _COOKIE_DB.search(low):
            return reason
        if any(n in low for n in needles):
            return reason
    return Reason.unknown


#: yt-dlp refusals a sign-in may get past (Dark Army's scouting reader, the same rule).
_SIGN_IN_REASONS = (Reason.bot_check, Reason.sign_in_required, Reason.po_token,
                    Reason.rate_limited)


def cookies_extracted(text: str) -> int:
    """The N of 'Extracted N cookies from <browser>', read before scrubbing."""
    best = 0
    for m in _EXTRACTED.finditer(text or ""):
        best = max(best, int(m.group(1)))
    return best


def normalize_browser(browser: Any):
    if isinstance(browser, str) and browser in BROWSERS:
        return browser, None
    return DEFAULT_BROWSER, "browser_setting_invalid"


# --------------------------------------------------------------------- argv

def build_ytdlp_args(ytdlp_path: str, video_id: str, work_dir: Any, browser: Optional[str],
                     captions_only: bool, extra_args=(), captions: bool = True) -> List[str]:
    args = [ytdlp_path, "--ignore-config", "--no-playlist", "--no-progress", "--newline"]
    if browser is not None:
        args += ["--cookies-from-browser", normalize_browser(browser)[0]]
    args += ["--socket-timeout", "30", "--retries", "3", "--fragment-retries", "3",
             "--write-info-json"]
    if captions or captions_only:
        args += ["--write-subs", "--write-auto-subs",
                 "--sub-langs", "en,en-orig,.*-orig,-live_chat", "--sub-format", "vtt/best",
                 "--sleep-subtitles", "2"]
    args += ["-o", "%s/%%(id)s.%%(ext)s" % str(work_dir).replace("%", "%%")]
    if captions_only:
        args += ["--skip-download"]
    else:
        args += ["-f", "bv*[height<=1080]+ba/b[height<=1080]/b", "-S", "ext:mp4:m4a",
                 "--merge-output-format", "mp4"]
    args += list(extra_args)
    args += ["--", canonical_url(video_id)]
    return args


# ---------------------------------------------------------------- rate limit

@contextlib.contextmanager
def acquire_slot(max_parallel: Any, lock_dir: Any, *, clock: Callable[[], float] = time.monotonic,
                 sleep: Callable[[float], Any] = time.sleep, wait_s: float = SLOT_WAIT_S,
                 wall: Callable[[], float] = time.time):
    """Hold one of at most max_parallel download slots, shared by every Magpie process."""
    try:
        n = int(max_parallel)
    except (TypeError, ValueError):
        n = 1
    n = max(1, min(4, n))
    lock_dir = Path(lock_dir)
    lock_dir.mkdir(parents=True, exist_ok=True)
    deadline = clock() + wait_s
    held = None
    try:
        while held is None:
            for i in range(n):
                fh = open(str(lock_dir / ("ytdlp-slot-%d.lock" % i)), "a+")
                try:
                    fcntl.flock(fh.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
                    held = fh
                    break
                except OSError:
                    fh.close()
            if held is None:
                remaining = deadline - clock()
                if remaining <= 0:
                    raise SlotBusy("all %d download slots are busy" % n)
                sleep(min(POLL_S, remaining))
        _wait_start_gap(lock_dir, sleep, wall)
        yield
    finally:
        if held is not None:
            try:
                fcntl.flock(held.fileno(), fcntl.LOCK_UN)
            finally:
                held.close()


def _wait_start_gap(lock_dir: Path, sleep, wall) -> None:
    with open(str(lock_dir / "ytdlp-start.lock"), "a+") as start:
        fcntl.flock(start.fileno(), fcntl.LOCK_EX)
        try:
            stamp = lock_dir / "ytdlp-last-start"
            last = None
            try:
                last = float(stamp.read_text(encoding="utf-8").strip())
            except (OSError, ValueError):
                last = None
            if last is not None:
                wait = last + START_GAP_S - wall()
                if wait > 0:
                    sleep(min(wait, START_GAP_S))
            try:
                stamp.write_text("%r" % wall(), encoding="utf-8")
            except OSError:
                pass
        finally:
            fcntl.flock(start.fileno(), fcntl.LOCK_UN)


# -------------------------------------------------------------------- result

@dataclass
class DownloadResult:
    status: str
    video_id: str
    url: str
    video_path: Optional[Path] = None
    info_path: Optional[Path] = None
    captions_path: Optional[Path] = None
    info: Dict[str, Any] = field(default_factory=dict)
    reason: Optional[str] = None
    warnings: List[str] = field(default_factory=list)
    cookies_read: bool = False
    premium_format: bool = False
    detail: str = ""
    hint: str = ""

    def to_dict(self) -> Dict[str, Any]:
        def p(v):
            return str(v) if v is not None else None
        return {
            "status": self.status, "video_id": self.video_id, "url": self.url,
            "video_path": p(self.video_path), "info_path": p(self.info_path),
            "captions_path": p(self.captions_path), "info": self.info,
            "reason": self.reason, "warnings": list(self.warnings),
            "cookies_read": self.cookies_read, "premium_format": self.premium_format,
            "detail": self.detail, "hint": self.hint,
        }


# ---------------------------------------------------------------- collection

def _allowlisted(raw: Any, video_id: str) -> Dict[str, Any]:
    out: Dict[str, Any] = {}
    if isinstance(raw, dict):
        for key in INFO_ALLOWLIST:
            if key in raw and not key.startswith("_"):
                out[key] = raw[key]
    out["id"] = video_id
    out["webpage_url"] = canonical_url(video_id)
    return out


def _caption_rank(name: str, video_id: str) -> int:
    lang = name[len(video_id) + 1:-len(".vtt")] if name.startswith(video_id + ".") else name
    if lang == "en":
        return 0
    if lang.endswith("-orig"):
        return 1
    if lang.startswith("en"):
        return 2
    return 3


def _collect(work: Path, out_dir: Path, video_id: str, want_video: bool):
    """Move the video and best captions out; write the allow-listed info file."""
    video = None
    if want_video:
        cands = [work / (video_id + ".mp4")]
        cands += [work / ("%s.%s" % (video_id, e)) for e in _VIDEO_EXTS if e != "mp4"]
        for c in cands:
            if c.is_file():
                video = out_dir / c.name
                os.replace(str(c), str(video))
                break
    captions = None
    vtts = sorted(f for f in work.glob(video_id + ".*.vtt") if f.is_file())
    if vtts:
        best = sorted(vtts, key=lambda f: (_caption_rank(f.name, video_id), f.name))[0]
        captions = out_dir / best.name
        os.replace(str(best), str(captions))
    info: Dict[str, Any] = {}
    info_path = None
    raw_file = work / (video_id + ".info.json")
    if raw_file.is_file():
        try:
            raw = json.loads(raw_file.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            raw = None
        if isinstance(raw, dict):
            info = _allowlisted(raw, video_id)
            info_path = out_dir / (video_id + ".info.json")
            fd = os.open(str(info_path), os.O_WRONLY | os.O_CREAT | os.O_TRUNC | os.O_NOFOLLOW, 0o600)
            with os.fdopen(fd, "w", encoding="utf-8") as fh:
                json.dump(info, fh, ensure_ascii=False, indent=2)
    return video, captions, info_path, info


def _clear(work: Path) -> None:
    for f in work.iterdir():
        try:
            if f.is_dir():
                shutil.rmtree(str(f), ignore_errors=True)
            else:
                f.unlink()
        except OSError:
            pass


def _height_bucket(info: Dict[str, Any]) -> str:
    h = info.get("height")
    if not isinstance(h, int) or isinstance(h, bool) or h <= 0:
        return "none"
    if h <= 480:
        return "le_480"
    if h <= 720:
        return "720"
    return "1080"


_FDA = ("give the app running Magpie (for example Terminal) Full Disk Access in "
        "System Settings > Privacy & Security.")
COOKIES_HINTS = {
    "chrome": "Chrome: allow the 'Chrome Safe Storage' Keychain prompt when macOS asks.",
    "firefox": ("Firefox: make sure it is installed and signed in to YouTube in a profile; "
                "you may also need to " + _FDA[0].lower() + _FDA[1:]),
    "safari": "Safari: " + _FDA,
}


def cookies_hint(browser: str) -> str:
    return COOKIES_HINTS.get(browser, COOKIES_HINTS[DEFAULT_BROWSER])


_WORK_NAME = re.compile(r"^\.work-[A-Za-z0-9_-]{11}-.+$")
# A live run may wait for a slot, then run twice (full, then captions-only).
SWEEP_AGE_S = SLOT_WAIT_S + 2 * RUN_TIMEOUT_S + 600


def sweep_stale_work(out_dir: Path, now: Callable[[], float] = time.time,
                     max_age: float = SWEEP_AGE_S) -> None:
    """Remove .work-* folders a killed run left behind; never follow a symlink."""
    try:
        entries = list(out_dir.glob(".work-*"))
    except OSError:
        return
    for e in entries:
        try:
            if not _WORK_NAME.match(e.name) or e.is_symlink() or not e.is_dir():
                continue
            if now() - e.stat().st_mtime > max_age:
                shutil.rmtree(str(e), ignore_errors=True)
        except OSError:
            continue


def _default_updater(settings, locate):
    outcome = ytdlp_update.maybe_update(settings, tools_mod.quiet_runner, locate,
                                        date.today(), ytdlp_update.default_save)
    return outcome.warning


# ------------------------------------------------------------------ download

def download(url_or_id: str, out_dir: Any, *, settings: Optional[Dict[str, Any]] = None,
             runner: Optional[Callable[..., Any]] = None,
             locate: Optional[Callable[[str], Optional[str]]] = None,
             updater: Optional[Callable[..., Any]] = None,
             lock_dir: Any = None, clock: Callable[[], float] = time.monotonic,
             sleep: Callable[[float], Any] = time.sleep,
             wall: Callable[[], float] = time.time) -> DownloadResult:
    video_id = _video_id_from(url_or_id)
    if video_id is None:
        raise ValueError(Reason.not_a_video.value)
    started = clock()
    if settings is None:
        settings = settings_mod.load()[0]
    locate = locate or toolpath.find_tool
    runner = runner or tools_mod.quiet_runner
    result = DownloadResult("failed", video_id, canonical_url(video_id))
    try:
        _run(result, Path(out_dir), settings, runner, locate, updater, lock_dir,
             clock, sleep, wall)
    finally:
        _track(result, int((clock() - started) * 1000))
    return result


def _fail(result: DownloadResult, reason: Reason) -> None:
    result.status = "failed"
    result.reason = reason.value


def _run(result, out_dir, settings, runner, locate, updater, lock_dir, clock, sleep, wall):
    video_id = result.video_id
    warnings = result.warnings
    try:
        warning = (updater or _default_updater)(settings, locate)
        if warning:
            warnings.append("ytdlp_update_failed")
    except Exception:
        warnings.append("ytdlp_update_failed")

    ytdlp = locate("yt-dlp")
    if not ytdlp:
        _fail(result, Reason.tool_missing)
        return
    browser, bad = normalize_browser(settings.get("browser", DEFAULT_BROWSER))
    if bad:
        warnings.append(bad)
    env = dict(os.environ)
    ffmpeg = locate("ffmpeg")
    if ffmpeg:
        env["PATH"] = os.path.dirname(ffmpeg) + os.pathsep + env.get("PATH", "")
    else:
        warnings.append("ffmpeg_missing")
    extra = tools_mod_pot_args(locate)

    out_dir.mkdir(parents=True, exist_ok=True)
    sweep_stale_work(out_dir, now=wall)
    work = None
    if lock_dir is None:
        lock_dir = settings_mod.settings_path().parent / "locks"
    seen_cookies = 0
    output_tail = ""
    try:
        try:
            with acquire_slot(settings.get("max_parallel", 2), lock_dir, clock=clock,
                              sleep=sleep, wall=wall):
                work = Path(tempfile.mkdtemp(prefix=".work-%s-" % video_id, dir=str(out_dir)))

                def attempt(captions_only: bool, with_browser: bool, captions: bool = True):
                    argv = build_ytdlp_args(ytdlp, video_id, work,
                                            browser if with_browser else None,
                                            captions_only, extra, captions=captions)
                    try:
                        proc = runner(argv, timeout=RUN_TIMEOUT_S, env=env)
                    except tools_mod.TimeoutExpired:
                        return 1, "timed out\n"
                    except OSError:
                        return 127, "tool_missing\n"
                    return proc.returncode, (proc.stderr or "") + "\n" + (proc.stdout or "")

                # Dark Army's order (its scouting reader works on the same Mac): signed out
                # first; the browser's sign-in is read only when YouTube asks for one, so a
                # browser macOS will not let Magpie read never blocks a public video.
                code, text = attempt(False, False)
                seen_cookies = max(seen_cookies, cookies_extracted(text))
                output_tail = text
                video, captions, info_path, info = _collect(work, out_dir, video_id, True)
                first_text, with_captions = text, True
                if video is None and code != 127 and captions_refused(text):
                    # The voice is transcribed locally anyway: fetch the video alone.
                    with_captions = False
                    warnings.append("captions_refused")
                    _clear(work)
                    code, text = attempt(False, False, captions=False)
                    output_tail += "\n" + text
                    video, captions2, info_path2, info2 = _collect(work, out_dir, video_id, True)
                    captions = captions2 or captions
                    if info_path2 is not None:
                        info_path, info = info_path2, info2
                signed_in = False
                if video is None and code != 127 and classify(text) in _SIGN_IN_REASONS:
                    signed_in = True
                    _clear(work)
                    code, text = attempt(False, True, captions=with_captions)
                    seen_cookies = max(seen_cookies, cookies_extracted(text))
                    output_tail += "\n" + text
                    if seen_cookies == 0:
                        warnings.append("cookies_not_read")
                    video, captions2, info_path2, info2 = _collect(work, out_dir, video_id, True)
                    captions = captions2 or captions
                    if info_path2 is not None:
                        info_path, info = info_path2, info2
                if video is not None:
                    result.status = "video"
                    if code != 0:
                        warnings.append("ytdlp_nonzero_exit")
                else:
                    if code == 127:
                        _fail(result, Reason.tool_missing)
                        return
                    reason = classify(text)
                    if not with_captions and reason not in _FALLBACK_REASONS:
                        # The retry's own words may say nothing useful: keep the first attempt's cause.
                        reason = classify(first_text)
                    if reason is Reason.unknown and code == 0:
                        warnings.append("no_video_file")
                    result.reason = reason.value
                    if reason in _FALLBACK_REASONS or captions_refused(text):
                        _clear(work)
                        code2, text2 = attempt(True, signed_in and reason is not Reason.cookies_unreadable)
                        seen_cookies = max(seen_cookies, cookies_extracted(text2))
                        output_tail = output_tail + "\n" + text2
                        _, captions2, info_path2, info2 = _collect(work, out_dir, video_id, False)
                        # Keep what the earlier attempts already saved when the retry brings nothing.
                        if info_path2 is not None:
                            info_path, info = info_path2, info2
                        captions = captions2 or captions
                        text = text + "\n" + text2
                        if info_path is not None:
                            result.status = "captions_only"
                            warnings.append("video_not_downloaded")
                        else:
                            result.status = "failed"
                    else:
                        result.status = "failed"
                result.video_path = video
                result.captions_path = captions
                result.info_path = info_path
                result.info = info
                if "cookies are no longer valid" in text.lower():
                    warnings.append("cookies_stale")
        except SlotBusy:
            _fail(result, Reason.busy)
            return
    finally:
        if work is not None:
            shutil.rmtree(str(work), ignore_errors=True)
        result.detail = scrub(output_tail)
        if result.reason == Reason.cookies_unreadable.value:
            result.hint = cookies_hint(browser)
        result.cookies_read = seen_cookies > 0
        fmt = str(result.info.get("format_note") or "")
        result.premium_format = result.status == "video" and "premium" in fmt.lower()
    if result.status == "video":
        result.reason = None


def tools_mod_pot_args(locate) -> List[str]:
    try:
        return toolpath.ytdlp_pot_args(locate)
    except Exception:
        return []


def _track(result: DownloadResult, duration_ms: int) -> None:
    if result.status == "failed":
        track("video_download_failed", {"reason": result.reason or Reason.unknown.value,
                                        "duration_ms": duration_ms})
        return
    track("video_downloaded", {
        "outcome": result.status,
        "reason": result.reason or "none",
        "cookies_read": result.cookies_read,
        "premium_format": result.premium_format,
        "height_bucket": _height_bucket(result.info) if result.status == "video" else "none",
        "duration_ms": duration_ms,
        "fell_back": result.status == "captions_only",
        "captions_refused": "captions_refused" in result.warnings,
    })
