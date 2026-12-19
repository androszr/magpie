"""Key frames: ffprobe reads the file, ffmpeg's scene detection cuts the pictures."""
from __future__ import annotations

import json
import os
import re
from typing import Callable, List, NamedTuple, Sequence, TypeVar

from magpie import tools

SCENE_THRESHOLD = 0.3
FLOOR_SECONDS = 30
MAX_FRAMES = 24
MAX_THUMBNAILS = 6
THUMB_WIDTH = 480
PROBE_TIMEOUT = 120
FRAMES_TIMEOUT = 7200
THUMB_TIMEOUT = 300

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
    argv = [ffprobe, "-v", "error", "-protocol_whitelist", "file", "-of", "json", "-show_format", "-show_streams", str(video_path)]
    try:
        proc = runner(argv, timeout=PROBE_TIMEOUT)
        data = json.loads(proc.stdout)
        if proc.returncode != 0 or not isinstance(data, dict):
            raise ValueError("unreadable")
    except (OSError, tools.TimeoutExpired, ValueError, TypeError):
        raise FramesError("unsupported_content", "ffprobe could not read the file")
    streams = [s for s in (data.get("streams") or []) if isinstance(s, dict)]
    kinds = [s.get("codec_type") for s in streams]
    fmt = data.get("format") if isinstance(data.get("format"), dict) else {}
    try:
        duration = float(fmt.get("duration"))
    except (TypeError, ValueError):
        duration = 0.0
    return ProbeInfo(duration, "audio" in kinds, "video" in kinds)


def select_filter() -> str:
    # SCENE_THRESHOLD and FLOOR_SECONDS written out: test_frames pins them to the constants.
    return ("scale='min(1280,iw)':-2,"
            "select='isnan(prev_selected_t)+gt(scene,0.3)+gte(t-prev_selected_t,30)',showinfo")


def build_ffmpeg_args(ffmpeg: str, video: str, frames_dir: str) -> List[str]:
    # The filter holds commas and quotes: one argv element, never a shell.
    return [ffmpeg, "-nostdin", "-y", "-protocol_whitelist", "file", "-i", str(video), "-an", "-vf", select_filter(),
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


def cut_frames(video: str, frames_dir: str, *, ffmpeg: str, runner: Callable = tools.quiet_runner) -> List[Frame]:
    os.makedirs(frames_dir, exist_ok=True)
    try:
        proc = runner(build_ffmpeg_args(ffmpeg, video, frames_dir), timeout=FRAMES_TIMEOUT)
    except (OSError, tools.TimeoutExpired):
        raise FramesError("frames_failed", "ffmpeg did not run")
    if proc.returncode != 0:
        raise FramesError("frames_failed", "ffmpeg failed")
    files = sorted(f for f in os.listdir(frames_dir) if re.match(r"^f_\d{4}\.jpg$", f))
    times = parse_showinfo(proc.stderr)
    if not files or len(files) != len(times):
        raise FramesError("frames_failed", "%d pictures but %d times" % (len(files), len(times)))
    frames = [Frame(n, t) for n, t in zip(files, times)]
    keep = thin_evenly(frames, MAX_FRAMES)
    keep_names = {f.name for f in keep}
    for f in frames:
        if f.name not in keep_names:
            try:
                os.unlink(os.path.join(frames_dir, f.name))
            except OSError:
                raise FramesError("frames_failed", "could not thin the pictures")
    return keep


def pick_thumbnails(cited: Sequence[str], limit: int = MAX_THUMBNAILS) -> List[str]:
    """Only frames Claude cited, once each, thinned evenly to at most `limit`."""
    unique: List[str] = []
    for name in cited:
        if name not in unique:
            unique.append(name)
    return thin_evenly(unique, limit)


def make_thumbnails(names: Sequence[str], frames_dir: str, out_dir: str, *, ffmpeg: str,
                    runner: Callable = tools.quiet_runner) -> List[str]:
    """Scale the chosen frames to THUMB_WIDTH into out_dir; return the names that worked."""
    os.makedirs(out_dir, exist_ok=True)
    made = []
    for name in names:
        dst = os.path.join(out_dir, name)
        argv = [ffmpeg, "-nostdin", "-y", "-v", "error", "-protocol_whitelist", "file",
                "-i", os.path.join(str(frames_dir), name),
                "-vf", "scale=%d:-2" % THUMB_WIDTH, "-q:v", "4", dst]
        try:
            proc = runner(argv, timeout=THUMB_TIMEOUT)
        except (OSError, tools.TimeoutExpired):
            continue
        if proc.returncode == 0 and os.path.isfile(dst):
            made.append(name)
    return made
