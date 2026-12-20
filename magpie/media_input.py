"""The one place that says which media files ffmpeg and ffprobe may open.

`-protocol_whitelist file` stops the tools reaching the network, but it does
not stop an indirection demuxer (`concat`, `hls` and similar) from opening
other local files named inside a crafted input. So every call also passes
`-format_whitelist`, and `frames.probe` refuses any other kind of file before a
sound or a picture is read.
"""
from __future__ import annotations

from typing import List

# mov: .mp4 .mov .m4v; matroska: .mkv .webm. These are the kinds behind
# ingest.VIDEO_SUFFIXES and youtube._VIDEO_EXTS (not imported: this module
# stays dependency-free).
ALLOWED_DEMUXERS = ("mov", "matroska")

# Lower-case substring of ffmpeg's "Format not on whitelist '...'" line.
WHITELIST_REFUSAL = "not on whitelist"


# A page's own audio (a podcast episode on an article page): plain audio
# containers only, never a playlist or file-list demuxer. mov covers .m4a.
AUDIO_DEMUXERS = ("mp3", "mov", "matroska", "ogg", "wav", "aac", "flac")


def input_guard_args() -> List[str]:
    """Input options; they must sit before `-i` (ffmpeg) or before the path (ffprobe)."""
    return ["-protocol_whitelist", "file", "-format_whitelist", ",".join(ALLOWED_DEMUXERS)]


def audio_guard_args() -> List[str]:
    """The same guard for a downloaded audio file: local file only, audio containers only."""
    return ["-protocol_whitelist", "file", "-format_whitelist", ",".join(AUDIO_DEMUXERS)]


def allowed_demuxer_failed(stderr) -> bool:
    """True when ffprobe's stderr shows an allowed demuxer opened the file and
    failed (a line starting `[mov,mp4,... @ 0x..]` or `[matroska,webm @ ...]`):
    a damaged or truncated video, not a playlist. A file no allowed demuxer
    claims (hls, a file list) leaves no such line."""
    for line in (stderr or "").splitlines():
        line = line.strip()
        for name in ALLOWED_DEMUXERS:
            if line.startswith("[" + name + ",") or line.startswith("[" + name + " "):
                return True
    return False


def is_allowed_format(format_name) -> bool:
    """True when ffprobe's `format_name` has an allowed demuxer as its first name
    (ffprobe lists a demuxer's aliases with the primary name first)."""
    if not isinstance(format_name, str) or not format_name.strip():
        return False
    first = format_name.split(",")[0].strip().lower()
    return first in ALLOWED_DEMUXERS
