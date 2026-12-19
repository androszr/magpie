"""Source classification and the ingester registry later steps plug into."""
from __future__ import annotations

import os
import sys
import traceback
from pathlib import Path
from typing import Callable, Dict, Optional, Tuple
from urllib.parse import urlparse

from magpie import kb_index
from magpie.progress import ERRORS, Emitter, Result

YOUTUBE_HOSTS = ("youtube.com", "www.youtube.com", "m.youtube.com",
                 "music.youtube.com", "youtu.be", "youtube-nocookie.com",
                 "www.youtube-nocookie.com")
VIDEO_SUFFIXES = (".mp4", ".mov", ".m4v", ".mkv", ".webm")
KINDS = ("article", "video", None)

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
    if "://" in s and parsed.scheme != "file":
        return None, "bad_url"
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


def run_ingest(source, kb_dir, role, emitter: Emitter, settings, force: bool = False) -> Result:
    emitter.progress("queued", "queued")
    kind, err = classify_source(source)
    if role == "baseline" and (kind != "video" or not Path(os.path.expanduser(source.strip())).is_file()):
        return Result("failed", kind=kind, error="baseline_needs_video")
    if err:
        return Result("failed", kind=kind, error=err)
    fn = INGESTERS.get(kind)
    if role == "baseline":
        fn = _baseline_ingester(force)
    if fn is None:
        return Result("failed", kind=kind, error="not_implemented")
    err_stream = emitter.err if emitter.err is not None else sys.stderr
    hook = _FilingEmitter(emitter, kb_dir)
    try:
        result = fn(source, kb_dir, role, hook, settings)
    except Exception:
        traceback.print_exc(file=err_stream)
        return Result("failed", kind=kind, error="internal")
    if isinstance(result, Result) and isinstance(result.note_path, os.PathLike):
        result.note_path = os.fspath(result.note_path)
    problem = _result_problem(result)
    if problem:
        err_stream.write("error: the %s ingester returned %s\n" % (kind, problem))
        return Result("failed", kind=kind, error="internal")
    if result.status == "ok":
        hook.rebuild()  # an ingester that never said "done" still gets its rebuild
        if hook.failed:
            result.warnings.append("index_not_updated")
    return result


def _baseline_ingester(force: bool) -> Callable:
    def run(source, kb_dir, role, emitter, settings):
        from magpie import baseline
        return baseline.run_baseline(os.path.expanduser(source.strip()), kb_dir, force, emitter,
                                     settings=settings)
    return run


class _FilingEmitter:
    """Wraps the emitter so the pages are rebuilt just before "done" goes out."""

    def __init__(self, emitter, kb_dir):
        self._emitter, self._kb_dir = emitter, kb_dir
        self.rebuilt = False
        self.failed = False

    def rebuild(self) -> None:
        if self.rebuilt:
            return
        self.rebuilt = True
        try:
            kb_index.rebuild_tracked(self._kb_dir, "ingest")
        except Exception:
            # The note is already filed: whatever goes wrong here costs the
            # pages, never the note (the result stays "ok" with a warning).
            self.failed = True

    def progress(self, stage, message=""):
        if stage == "done":
            self.rebuild()
        return self._emitter.progress(stage, message)

    def __getattr__(self, name):
        return getattr(self._emitter, name)


def _result_problem(r) -> Optional[str]:
    """Why r breaks the result-line contract, or None when it is valid."""
    if not isinstance(r, Result):
        return "a %s, not a Result" % type(r).__name__
    for name in ("note_path", "title"):
        value = getattr(r, name)
        if value is not None and not isinstance(value, str):
            return "a %s that is a %s, not text" % (name, type(value).__name__)
    if r.kind not in KINDS:
        return "an unknown kind %r" % (r.kind,)
    if not isinstance(r.warnings, list) or not all(isinstance(w, str) for w in r.warnings):
        return "warnings that are not a list of text"
    if r.status == "ok":
        return "an ok result with an error" if r.error is not None else None
    if r.status == "failed":
        return None if r.error in ERRORS else "an unknown error reason %r" % (r.error,)
    return "an unknown status %r" % (r.status,)


def _register_defaults() -> None:
    from magpie import article
    from magpie import video
    register("article", article.ingest_article)
    register("video", video.ingest_source)


_register_defaults()
