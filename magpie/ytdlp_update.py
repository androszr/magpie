"""Weekly yt-dlp self-update. Never raises, never blocks an ingest."""
from __future__ import annotations

import time
from dataclasses import dataclass
from datetime import date
from typing import Any, Callable, Dict, Optional

from magpie import settings as settings_mod
from magpie.analytics import track
from magpie.toolpath import is_homebrew_install

UPDATE_TIMEOUT = 300
DUE_AFTER_DAYS = 7


def default_save(**kv) -> None:
    for key, value in kv.items():
        settings_mod.set_value(key, value, track_change=False)


@dataclass
class UpdateOutcome:
    ran: bool
    ok: bool
    warning: Optional[str] = None
    reason: Optional[str] = None
    method: Optional[str] = None


def _due(value: Any, today: date) -> bool:
    if not isinstance(value, str):
        return True
    try:
        return (today - date.fromisoformat(value)).days > DUE_AFTER_DAYS
    except ValueError:
        return True


def _fail(method: str, reason: str) -> UpdateOutcome:
    track("ytdlp_update_failed", {"method": method, "reason": reason})
    return UpdateOutcome(True, False, "ytdlp_update_failed", reason, method)


def maybe_update(settings: Dict[str, Any], runner: Callable[..., Any],
                 locate: Callable[[str], Optional[str]], today: date,
                 save: Callable[..., Any]) -> UpdateOutcome:
    method = "none"
    try:
        if not _due(settings.get("ytdlp_last_update"), today):
            return UpdateOutcome(False, True)
        path = locate("yt-dlp")
        if not path:
            return _fail(method, "not_found")
        if is_homebrew_install(path):
            method = "brew"
            brew = locate("brew")
            if not brew:
                return _fail(method, "brew_missing")
            argv = [brew, "upgrade", "yt-dlp"]
        else:
            method = "self"
            argv = [path, "-U"]
        started = time.time()
        try:
            r = runner(argv, timeout=UPDATE_TIMEOUT)
        except Exception as e:
            reason = "timeout" if type(e).__name__ == "TimeoutExpired" else "error"
            return _fail(method, reason)
        if r.returncode != 0:
            return _fail(method, "exit_nonzero")
        warning = None
        try:
            save(ytdlp_last_update=today.isoformat())
        except Exception:
            warning = "ytdlp_update_date_not_saved"
        track("ytdlp_updated", {"method": method,
                                "duration_ms": int((time.time() - started) * 1000)})
        return UpdateOutcome(True, True, warning, "save_failed" if warning else None, method)
    except Exception:
        try:
            return _fail(method, "error")
        except Exception:
            return UpdateOutcome(True, False, "ytdlp_update_failed", "error", method)
