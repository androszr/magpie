"""Health check: every outside tool Magpie leans on, found or missing, with a fix."""
from __future__ import annotations

import json
import os
import re
from dataclasses import dataclass
from datetime import date
from typing import Any, Callable, Dict, List, Optional, Tuple

from magpie import toolpath

PROBE_TIMEOUT = 15
LOCAL_ENGINES = {"whisperkit", "whispercpp", "parakeet", "parakeet-pro"}
BROWSER_APPS = {
    "chrome": "/Applications/Google Chrome.app",
    "firefox": "/Applications/Firefox.app",
    "safari": "/Applications/Safari.app",
}
UPDATE_DUE_DAYS = 7
BOOTSTRAP = "run scripts/bootstrap.sh"


@dataclass
class Check:
    name: str
    required: bool
    status: str  # found | missing | warn
    path: Optional[str] = None
    version: Optional[str] = None
    detail: str = ""
    hint: str = ""

    @property
    def ok(self) -> bool:
        return self.status != "missing" or not self.required

    def to_dict(self) -> Dict[str, Any]:
        return {"name": self.name, "required": self.required, "status": self.status,
                "path": self.path, "version": self.version,
                "detail": self.detail, "hint": self.hint}


# ---- pure parsers -------------------------------------------------------

def parse_mw_models(text: str) -> List[Tuple[str, str, bool]]:
    """Rows of `mw models list` as (id, name, selected); the header is skipped."""
    rows = []
    for line in (text or "").splitlines():
        raw = line.strip()
        if not raw:
            continue
        selected = raw.startswith("\u25b8")
        if selected:
            raw = raw[1:].strip()
        parts = re.split(r"\s{2,}", raw)
        ident = parts[0].split()[0] if parts and parts[0].split() else ""
        if not ident or ident == "ID":
            continue
        name = parts[1] if len(parts) > 1 else ""
        rows.append((ident, name, selected))
    return rows


def parse_version(tool: str, text: str) -> str:
    first = ((text or "").strip().splitlines() or [""])[0]
    m = re.search(r"\d+(?:\.\d+)+", first)
    return m.group(0) if m else first.strip()


def plugin_loaded(verbose_text: str) -> bool:
    for line in (verbose_text or "").splitlines():
        low = line.lower()
        if "bgutil" in low and ("po token providers" in low or "plugin directories" in low):
            return True
    return False


def _major(version: str) -> int:
    m = re.match(r"(\d+)", version or "")
    return int(m.group(1)) if m else 0


def is_local_model(model_id: str) -> bool:
    return model_id.split(":", 1)[0] in LOCAL_ENGINES


# ---- probing ------------------------------------------------------------

class _Probe:
    def __init__(self, runner: Callable[..., Any], locate: Callable[[str], Optional[str]]):
        self.runner = runner
        self.locate = locate

    def run(self, argv: List[str]) -> Optional[Tuple[int, str]]:
        """(returncode, stdout+stderr) or None when it never answered."""
        try:
            r = self.runner(argv, timeout=PROBE_TIMEOUT)
        except Exception:
            return None
        return r.returncode, (r.stdout or "") + (r.stderr or "")


def _simple(p: _Probe, name: str, tool: str, args: List[str], hint: str,
            required: bool = True) -> Check:
    path = p.locate(tool)
    if not path:
        return Check(name, required, "missing", None, None, "not found", hint)
    out = p.run([path] + args)
    if out is None:
        return Check(name, required, "missing", path, None, "did not answer", hint)
    code, text = out
    if code != 0:
        return Check(name, required, "missing", path, None, "exited %d" % code, hint)
    return Check(name, required, "found", path, parse_version(tool, text), "", "")


def _days_since(value: Any, today: date) -> Optional[int]:
    if not isinstance(value, str):
        return None
    try:
        return (today - date.fromisoformat(value)).days
    except ValueError:
        return None


def run_checks(runner: Callable[..., Any], locate: Callable[[str], Optional[str]],
               settings: Dict[str, Any], today: Optional[date] = None,
               plugin_dirs: Optional[List[str]] = None,
               server_home: Optional[str] = None,
               app_exists: Callable[[str], bool] = os.path.isdir) -> List[Check]:
    p = _Probe(runner, locate)
    today = today or date.today()
    checks: List[Check] = []

    checks.append(_simple(p, "claude", "claude", ["--version"],
                          "install Claude Code and sign in"))

    ytdlp = _simple(p, "yt-dlp", "yt-dlp", ["--version"], "brew install yt-dlp, or " + BOOTSTRAP)
    last = settings.get("ytdlp_last_update")
    age = _days_since(last, today)
    if ytdlp.status == "found":
        ytdlp.detail = "last update %s" % (last if age is not None else "never")
        if age is None or age > UPDATE_DUE_DAYS:
            ytdlp.detail += ", update due"
    checks.append(ytdlp)

    # pot-plugin: read the output of `yt-dlp -v`, never its exit code.
    ytdlp_path = ytdlp.path
    loaded = False
    saw_plugin_line = False
    if ytdlp_path:
        out = p.run([ytdlp_path, "-v"])
        if out is not None:
            loaded = plugin_loaded(out[1])
            saw_plugin_line = "plugin" in out[1].lower()
    dirs = plugin_dirs if plugin_dirs is not None else toolpath.ytdlp_plugin_dirs()
    zip_present = any(os.path.isfile(os.path.join(d, "bgutil-ytdlp-pot-provider.zip")) for d in dirs)
    if loaded:
        checks.append(Check("pot-plugin", False, "found", None, None, "loaded by yt-dlp", ""))
    elif zip_present and not saw_plugin_line:
        checks.append(Check("pot-plugin", False, "found", None, None, "plugin zip present", ""))
    else:
        checks.append(Check("pot-plugin", False, "warn", None, None, "not loaded by yt-dlp",
                            BOOTSTRAP))

    home = server_home if server_home is not None else toolpath.BGUTIL_SERVER_HOME
    if os.path.isdir(os.path.join(home, "node_modules")):
        checks.append(Check("pot-provider", False, "found", home, None, "", ""))
    else:
        checks.append(Check("pot-provider", False, "warn", None, None, "not built", BOOTSTRAP))

    checks.append(_simple(p, "ffmpeg", "ffmpeg", ["-version"], "brew install ffmpeg"))
    checks.append(_simple(p, "ffprobe", "ffprobe", ["-version"], "brew install ffmpeg"))

    checks.append(_js_runtime(p))

    mw_check, models = _mw(p)
    checks.append(mw_check)

    want = settings.get("transcribe_model")
    if mw_check.status == "found" and want in [m[0] for m in models if is_local_model(m[0])]:
        checks.append(Check("transcribe-model", False, "found", None, None, str(want), ""))
    else:
        checks.append(Check("transcribe-model", False, "warn", None, None,
                            "%s is not a listed local model" % want,
                            "magpie settings set transcribe_model <id from: mw models list>"))

    checks.append(_simple(p, "trafilatura", "trafilatura", ["--version"],
                          "brew install trafilatura, or " + BOOTSTRAP))

    browser = settings.get("browser")
    app = BROWSER_APPS.get(browser) if isinstance(browser, str) else None
    if app and app_exists(app):
        checks.append(Check("browser", False, "found", app, None, str(browser), ""))
    else:
        checks.append(Check("browser", False, "warn", None, None,
                            "%s is not installed" % browser,
                            "magpie settings set browser chrome|firefox|safari"))

    import sqlite3
    from magpie import kb_db
    if kb_db.has_fts5():
        checks.append(Check("sqlite-fts5", False, "found", None, sqlite3.sqlite_version,
                            "search index can work on this Mac", ""))
    else:
        checks.append(Check("sqlite-fts5", False, "warn", None, sqlite3.sqlite_version,
                            "this SQLite has no FTS5; search uses the plain word search",
                            "use the system python3 (/usr/bin/python3)"))
    return checks


def _js_runtime(p: _Probe) -> Check:
    hint = "brew install deno, or " + BOOTSTRAP
    deno = p.locate("deno")
    deno_note = ""
    if deno:
        out = p.run([deno, "--version"])
        if out is not None and out[0] == 0:
            ver = parse_version("deno", out[1])
            if _major(ver) >= 2:
                return Check("js-runtime", True, "found", deno, ver, "deno", "")
            deno_note = "deno %s is older than 2; " % ver
        else:
            deno_note = "deno did not answer; "
    node = p.locate("node")
    if node:
        out = p.run([node, "--version"])
        if out is not None and out[0] == 0:
            ver = parse_version("node", out[1])
            if _major(ver) >= 22:
                return Check("js-runtime", True, "found", node, ver, "node", "")
            return Check("js-runtime", True, "missing", node, ver,
                         deno_note + "node %s is older than 22" % ver, hint)
    return Check("js-runtime", True, "missing", None, None,
                 deno_note + "no deno 2 or node 22 found", hint)


def _mw(p: _Probe) -> Tuple[Check, List[Tuple[str, str, bool]]]:
    hint = "download a local model in MacWhisper; never choose a cloud engine"
    path = p.locate("mw")
    if not path:
        return Check("mw", True, "missing", None, None, "not found",
                     "install MacWhisper and download a local model"), []
    ver = p.run([path, "version"])
    if ver is None:
        return Check("mw", True, "missing", path, None, "did not answer", hint), []
    listing = p.run([path, "models", "list"])
    if listing is None:
        return Check("mw", True, "missing", path, None, "did not answer", hint), []
    models = parse_mw_models(listing[1])
    local = [m for m in models if is_local_model(m[0])]
    version = parse_version("mw", ver[1]) if ver[0] == 0 else None
    if not local:
        return Check("mw", True, "missing", path, version, "no local model", hint), models
    return Check("mw", True, "found", path, version, "%d local model(s)" % len(local), ""), models


# ---- output -------------------------------------------------------------

def exit_code(checks: List[Check]) -> int:
    return 1 if any(c.required and c.status == "missing" for c in checks) else 0


def _missing_required(checks: List[Check]) -> List[str]:
    return [c.name for c in checks if c.required and c.status == "missing"]


def render_text(checks: List[Check]) -> str:
    lines = []
    for c in checks:
        label = {"found": "found", "missing": "MISSING", "warn": "warn"}[c.status]
        bits = [label.ljust(7), c.name.ljust(16), (c.version or "").ljust(8), c.path or ""]
        line = "  ".join(bits).rstrip()
        extra = c.detail
        if c.hint:
            extra = (extra + "; " if extra else "") + c.hint
        if extra:
            line += "  \u2014 " + extra
        lines.append(line)
    missing = _missing_required(checks)
    lines.append("All required tools found." if not missing
                 else "Missing required tools: %s." % ", ".join(missing))
    return "\n".join(lines) + "\n"


def render_json(checks: List[Check]) -> str:
    return json.dumps({"event": "doctor", "ok": exit_code(checks) == 0,
                       "tools": [c.to_dict() for c in checks]}, ensure_ascii=False) + "\n"
