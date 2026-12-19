"""Key frames: ffprobe reads the file, ffmpeg's scene detection cuts the pictures."""
from __future__ import annotations

import json
import os
import re
from typing import Callable, List, NamedTuple, Sequence, Tuple, TypeVar

from magpie import media_input, tools

# A talk is mostly slides: a slide change in a speaker-and-slides layout
# scores well under 0.3, so the threshold is low; a one-second gap keeps a
# camera cut or a build animation from flooding the cut, mpdecimate drops a
# picture that barely differs from the one before (the same slide), and the
# floor still takes a picture every 3 s, so a fade, an animation or a slow
# build that never scores as a change is still seen. Wide enough that the
# words on a slide stay readable.
#
# How many are kept grows with the video: twenty a minute, never fewer than
# MIN_FRAMES, never more than MAX_FRAMES (two hours' worth). Only a video
# that changes more than that loses any, and then the 3-second backup
# pictures go first (on a talk they are mostly the speaker), slide changes
# last. The note keeps every one, and every one is read and its slide written
# down (understand.read_slides). Only when that written record could not be
# made does Claude open pictures itself: at most LOOK_FRAMES, chosen the same way.
SCENE_THRESHOLD = 0.1
SCENE_GAP_SECONDS = 1
FLOOR_SECONDS = 3
FRAMES_PER_MINUTE = 20
MIN_FRAMES = 120
MAX_FRAMES = 2400
LOOK_FRAMES = 48
MAX_WIDTH = 1568
PROBE_TIMEOUT = 120
FRAMES_TIMEOUT = 7200

T = TypeVar("T")


class FramesError(Exception):
    def __init__(self, reason: str, detail: str = ""):
        super().__init__(reason if not detail else "%s: %s" % (reason, detail))
        self.reason = reason
        self.detail = detail


class ProbeInfo(NamedTuple):
    duration: float
    has_audio: bool
    has_video: bool


class Frame(NamedTuple):
    name: str
    t: float


def probe(video_path: str, *, ffprobe: str, runner: Callable = tools.quiet_runner) -> ProbeInfo:
    argv = [ffprobe, "-v", "error", *media_input.input_guard_args(), "-of", "json",
            "-show_format", "-show_streams", str(video_path)]
    try:
        proc = runner(argv, timeout=PROBE_TIMEOUT)
        if media_input.WHITELIST_REFUSAL in (proc.stderr or "").lower():
            raise FramesError("unsupported_video_format", "not a plain video file")
        data = json.loads(proc.stdout)
        if not isinstance(data, dict):
            raise ValueError("unreadable")
        if (proc.returncode != 0 and not data.get("format")
                and not media_input.allowed_demuxer_failed(proc.stderr)):
            # With the format whitelist ffprobe skips a playlist's demuxer and
            # answers an empty object with no allowed demuxer in stderr: the file
            # is not a plain video. A mov or matroska demuxer that tried and
            # failed (damaged file) stays unsupported_content below.
            raise FramesError("unsupported_video_format", "not a plain video file")
        if proc.returncode != 0:
            raise ValueError("unreadable")
    except (OSError, tools.TimeoutExpired, ValueError, TypeError):
        raise FramesError("unsupported_content", "ffprobe could not read the file")
    streams = [s for s in (data.get("streams") or []) if isinstance(s, dict)]
    kinds = [s.get("codec_type") for s in streams]
    fmt = data.get("format") if isinstance(data.get("format"), dict) else {}
    if not media_input.is_allowed_format(fmt.get("format_name")):
        raise FramesError("unsupported_video_format", "not a plain video file")
    try:
        duration = float(fmt.get("duration"))
    except (TypeError, ValueError):
        duration = 0.0
    return ProbeInfo(duration, "audio" in kinds, "video" in kinds)


def select_filter() -> str:
    return ("scale='min(%d,iw)':-2,select='isnan(prev_selected_t)"
            "+gt(scene,%s)*gte(t-prev_selected_t,%d)+gte(t-prev_selected_t,%d)',"
            "mpdecimate,showinfo" % (MAX_WIDTH, SCENE_THRESHOLD, SCENE_GAP_SECONDS,
                                     FLOOR_SECONDS))


def build_ffmpeg_args(ffmpeg: str, video: str, frames_dir: str) -> List[str]:
    # The filter holds commas and quotes: one argv element, never a shell.
    return [ffmpeg, "-nostdin", "-y", *media_input.input_guard_args(), "-i", str(video), "-an", "-vf", select_filter(),
            "-fps_mode", "vfr", "-q:v", "3", os.path.join(str(frames_dir), "f_%04d.jpg")]


_PTS = re.compile(r"pts_time:\s*(-?[0-9]+(?:\.[0-9]+)?)")


def parse_showinfo(stderr: str) -> List[float]:
    return [float(m.group(1)) for line in (stderr or "").splitlines()
            if "Parsed_showinfo" in line or "showinfo" in line
            for m in [_PTS.search(line)] if m]


def thin_evenly(items: Sequence[T], k: int) -> List[T]:
    """All items when there are at most k; else k including first and last, evenly spaced."""
    n = len(items)
    if k <= 0:
        return []
    if n <= k:
        return list(items)
    if k == 1:
        return [items[0]]
    idx = [round(i * (n - 1) / (k - 1)) for i in range(k)]
    out, seen = [], set()
    for i in idx:
        if i not in seen:
            seen.add(i)
            out.append(items[i])
    return out


def frame_cap(duration_s: float) -> int:
    """How many pictures a video of this length may keep."""
    per_minute = int(-(-max(duration_s, 0.0) * FRAMES_PER_MINUTE // 60))
    return max(MIN_FRAMES, min(MAX_FRAMES, per_minute))


def is_floor_pick(prev_t: float, t: float) -> bool:
    """True when a picture came from the 3-second backup, not a change on
    screen: it lands a whole number of floor periods after the one before
    (more than one when mpdecimate dropped those between)."""
    gap = t - prev_t
    k = round(gap / FLOOR_SECONDS)
    return k >= 1 and abs(gap - k * FLOOR_SECONDS) < 0.25


def thin_for_cap(frames: Sequence[Frame], cap: int) -> List[Frame]:
    """All frames when they fit; else drop backup pictures first (evenly),
    and thin the rest evenly only when even that is not enough. The first
    and the last picture always stay."""
    n = len(frames)
    if n <= cap:
        return list(frames)
    floor = [i for i in range(1, n - 1) if is_floor_pick(frames[i - 1].t, frames[i].t)]
    drop_needed = n - cap
    if len(floor) >= drop_needed:
        kept_floor = set(thin_evenly(floor, len(floor) - drop_needed))
        dropped = set(floor) - kept_floor
        return [f for i, f in enumerate(frames) if i not in dropped]
    floor_set = set(floor)
    changes = [f for i, f in enumerate(frames) if i not in floor_set]
    return thin_evenly(changes, cap)


def look_frames(frames: Sequence[Frame]) -> List[Frame]:
    """The frames Claude is asked to open: at most LOOK_FRAMES, slide changes first."""
    return thin_for_cap(frames, LOOK_FRAMES)


_FRAME_FILE = re.compile(r"^f_(\d{4,})\.jpg$")


def cut_frames(video: str, frames_dir: str, *, ffmpeg: str, runner: Callable = tools.quiet_runner,
               duration: float = 0.0) -> Tuple[List[Frame], int]:
    """`(kept frames, how many ffmpeg cut before thinning)`."""
    os.makedirs(frames_dir, exist_ok=True)
    try:
        proc = runner(build_ffmpeg_args(ffmpeg, video, frames_dir), timeout=FRAMES_TIMEOUT)
    except (OSError, tools.TimeoutExpired):
        raise FramesError("frames_failed", "ffmpeg did not run")
    if proc.returncode != 0:
        raise FramesError("frames_failed", "ffmpeg failed")
    files = sorted((f for f in os.listdir(frames_dir) if _FRAME_FILE.match(f)),
                   key=lambda f: int(_FRAME_FILE.match(f).group(1)))
    times = parse_showinfo(proc.stderr)
    if not files or len(files) != len(times):
        raise FramesError("frames_failed", "%d pictures but %d times" % (len(files), len(times)))
    frames = [Frame(n, t) for n, t in zip(files, times)]
    keep = thin_for_cap(frames, frame_cap(duration if duration > 0 else frames[-1].t))
    keep_names = {f.name for f in keep}
    for f in frames:
        if f.name not in keep_names:
            try:
                os.unlink(os.path.join(frames_dir, f.name))
            except OSError:
                raise FramesError("frames_failed", "could not thin the pictures")
    return keep, len(frames)
