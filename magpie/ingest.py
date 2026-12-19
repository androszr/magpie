"""Source classification and the ingester registry later steps plug into."""
from __future__ import annotations

import os
import sys
import traceback
from pathlib import Path
from typing import Callable, Dict, Optional, Tuple
from urllib.parse import urlparse

from magpie.progress import Emitter, Result

YOUTUBE_HOSTS = ("youtube.com", "www.youtube.com", "m.youtube.com",
                 "music.youtube.com", "youtu.be")
VIDEO_SUFFIXES = (".mp4", ".mov", ".m4v", ".mkv", ".webm")

INGESTERS: Dict[str, Callable] = {}


def register(kind: str, fn: Callable) -> None:
    INGESTERS[kind] = fn


def classify_source(s: str) -> Tuple[Optional[str], Optional[str]]:
    s = (s or "").strip()
    if not s:
        return None, "unsupported_input"
    parsed = urlparse(s)
    if parsed.scheme in ("http", "https") and parsed.netloc:
        host = (parsed.hostname or "").lower()
        return ("video" if host in YOUTUBE_HOSTS else "article"), None
    if "://" in s or (parsed.scheme and not os.path.exists(os.path.expanduser(s))
                      and "/" not in s and not s.startswith("~")):
        return None, "unsupported_input"
    path = Path(os.path.expanduser(s))
    if path.is_file():
        if path.suffix.lower() in VIDEO_SUFFIXES:
            return "video", None
        return None, "unsupported_input"
    if "/" in s or s.startswith("~"):
        return None, "not_found"
    return None, "unsupported_input"


def run_ingest(source, kb_dir, role, emitter: Emitter, settings) -> Result:
    emitter.progress("queued", "queued")
    kind, err = classify_source(source)
    if err:
        return Result("failed", kind=kind, error=err)
    fn = INGESTERS.get(kind)
    if fn is None:
        return Result("failed", kind=kind, error="not_implemented")
    try:
        return fn(source, kb_dir, role, emitter, settings)
    except Exception:
        traceback.print_exc(file=emitter.err if emitter.err is not None else sys.stderr)
        return Result("failed", kind=kind, error="internal")
