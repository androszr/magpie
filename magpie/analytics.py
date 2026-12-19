"""Local-only usage log. Never a network call, never raises."""
from __future__ import annotations

import json
import os
import uuid
from datetime import datetime, timezone
from pathlib import Path

from magpie import __version__

_MAX_STR = 64


def log_path() -> Path:
    env = os.environ.get("MAGPIE_ANALYTICS_LOG")
    if env:
        return Path(env).expanduser()
    return Path("~/Library/Application Support/Magpie/analytics/events.jsonl").expanduser()


def _anon_id(folder: Path) -> str:
    p = folder / "anon-id"
    try:
        existing = p.read_text(encoding="utf-8").strip()
        if existing:
            return existing
    except OSError:
        pass
    new = str(uuid.uuid4())
    p.write_text(new, encoding="utf-8")
    return new


def _safe(props):
    out = {}
    for k, v in (props or {}).items():
        if not isinstance(k, str):
            continue
        if v is None or isinstance(v, (bool, int, float)):
            out[k] = v
        elif isinstance(v, str) and len(v) <= _MAX_STR:
            out[k] = v
    return out


def track(event, props=None):
    try:
        if os.environ.get("MAGPIE_ANALYTICS") == "off":
            return
        path = log_path()
        path.parent.mkdir(parents=True, exist_ok=True)
        line = {
            "ts": datetime.now(timezone.utc).isoformat(timespec="seconds"),
            "event": event,
            "anon_id": _anon_id(path.parent),
            "app": "magpie",
            "app_version": __version__,
            "platform": "macos",
            "build": "debug",
        }
        for k, v in _safe(props).items():
            line.setdefault(k, v)
        with open(str(path), "a", encoding="utf-8") as fh:
            fh.write(json.dumps(line, ensure_ascii=False) + "\n")
    except Exception:
        return
