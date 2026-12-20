"""Tolerant settings: a broken or missing entry never breaks the command."""
from __future__ import annotations

import json
import os
import re
import sys
import tempfile
from datetime import date
from pathlib import Path
from typing import Any, Callable, Dict, List, Tuple

from magpie.analytics import track

DEFAULTS: Dict[str, Any] = {
    "kb_dir": "~/Magpie/Knowledge",
    "browser": "chrome",
    "max_parallel": 2,
    "open_when_done": False,
    "transcribe_model": "parakeet-pro:nvidia_parakeet-v3_494MB",
    "ytdlp_last_update": None,
}

BROWSERS = ("firefox", "chrome", "safari")
CLOUD_PREFIXES = ("openai:", "deepgram:", "elevenlabs:", "cloud")
_ISO_DATE = re.compile(r"^\d{4}-\d{2}-\d{2}$")


def settings_path() -> Path:
    env = os.environ.get("MAGPIE_SETTINGS")
    if env:
        return Path(env).expanduser()
    return Path("~/Library/Application Support/Magpie/settings.json").expanduser()


def _valid(key: str, value: Any) -> bool:
    if key == "kb_dir":
        return isinstance(value, str) and bool(value.strip())
    if key == "browser":
        return isinstance(value, str) and value in BROWSERS
    if key == "max_parallel":
        return isinstance(value, int) and not isinstance(value, bool) and 1 <= value <= 4
    if key == "open_when_done":
        return isinstance(value, bool)
    if key == "transcribe_model":
        return (isinstance(value, str) and bool(value.strip())
                and not value.strip().lower().startswith(CLOUD_PREFIXES))
    if key == "ytdlp_last_update":
        if value is None:
            return True
        if isinstance(value, str) and _ISO_DATE.match(value):
            try:
                date.fromisoformat(value)
                return True
            except ValueError:
                return False
        return False
    return True


def load() -> Tuple[Dict[str, Any], List[str]]:
    settings = dict(DEFAULTS)
    warnings: List[str] = []
    path = settings_path()
    try:
        raw = path.read_text(encoding="utf-8")
    except FileNotFoundError:
        return settings, warnings
    except (OSError, UnicodeDecodeError):
        warnings.append("settings file unreadable; using defaults")
        return settings, warnings
    try:
        data = json.loads(raw)
    except ValueError:
        warnings.append("settings file is not valid JSON; using defaults")
        return settings, warnings
    if not isinstance(data, dict):
        warnings.append("settings file is not a JSON object; using defaults")
        return settings, warnings
    for key, value in data.items():
        if key in DEFAULTS:
            if _valid(key, value):
                settings[key] = value
            else:
                warnings.append("setting %s has an invalid value; using the default" % key)
        else:
            settings[key] = value
    return settings, warnings


def kb_dir(settings: Dict[str, Any]) -> Path:
    return Path(str(settings.get("kb_dir") or DEFAULTS["kb_dir"])).expanduser()


def save(d: Dict[str, Any]) -> Path:
    path = settings_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(dir=str(path.parent), prefix=".settings-", suffix=".tmp")
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as fh:
            json.dump(d, fh, indent=2, sort_keys=True, ensure_ascii=False)
            fh.write("\n")
        os.replace(tmp, str(path))
    except BaseException:
        try:
            os.unlink(tmp)
        except OSError:
            pass
        raise
    return path


def coerce(key: str, raw: str) -> Any:
    """Turn the command-line text into the key's value or raise ValueError."""
    if key not in DEFAULTS:
        raise ValueError("unknown setting: %s" % key)
    value: Any = raw
    if key == "max_parallel":
        try:
            value = int(raw)
        except ValueError:
            raise ValueError("max_parallel must be a whole number 1 to 4")
    elif key == "open_when_done":
        if raw.lower() not in ("true", "false"):
            raise ValueError("open_when_done must be true or false")
        value = raw.lower() == "true"
    elif key == "kb_dir":
        value = os.path.expanduser(raw.strip())
        if not os.path.isabs(value):
            raise ValueError("kb_dir must be an absolute folder path")
    elif key == "ytdlp_last_update" and raw.lower() in ("null", "none", ""):
        value = None
    if not _valid(key, value):
        raise ValueError("invalid value for %s: %s" % (key, raw))
    return value


def _backup_path(path: Path) -> Path:
    cand = path.with_name(path.name + ".bak")
    n = 2
    while cand.exists():
        cand = path.with_name("%s.bak-%d" % (path.name, n))
        n += 1
    return cand


def _raw_for_update() -> Dict[str, Any]:
    """The on-disk object as-is; a broken file is moved aside first."""
    path = settings_path()
    try:
        raw = path.read_text(encoding="utf-8")
    except FileNotFoundError:
        return {}
    except (OSError, UnicodeDecodeError):
        raw = None
    data = None
    if raw is not None:
        try:
            data = json.loads(raw)
        except ValueError:
            data = None
    if isinstance(data, dict):
        return data
    backup = _backup_path(path)
    os.replace(str(path), str(backup))
    sys.stderr.write("warning: settings file was unreadable; moved to %s\n" % backup)
    return {}


def set_value(key: str, raw: str, track_change: bool = True) -> Any:
    value = coerce(key, raw)
    current = _raw_for_update()
    current[key] = value
    save(current)
    if track_change:
        track("settings_changed", {"key": key})
    return value


def update_raw(mutator: Callable[[Dict[str, Any]], Any]) -> Any:
    """Read the file as-is, let `mutator` change it in place, save it atomically.

    Every key the mutator leaves alone survives, unknown ones included. The keys
    `knowledge_bases` and `current_kb` sit outside DEFAULTS on purpose (an older
    build keeps them untouched and `settings set` refuses them): `magpie.bases`
    owns them and writes them only through here.
    """
    current = _raw_for_update()
    result = mutator(current)
    save(current)
    return result
