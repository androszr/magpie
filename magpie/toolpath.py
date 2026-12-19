"""Find an external tool wherever the Mac keeps it.

A menu-bar app's child process inherits launchd's minimal PATH
(/usr/bin:/bin:/usr/sbin:/sbin), which holds none of Homebrew's tools. Every
later step (03, 05, 06) must locate yt-dlp, ffmpeg, mw, trafilatura and the
rest through find_tool, never through a bare command name.
"""
from __future__ import annotations

import os
import shutil
from typing import List, Optional

KNOWN_DIRS = ["/opt/homebrew/bin", "/usr/local/bin", "~/.deno/bin", "~/.local/bin"]
MW_PATH = "/Applications/MacWhisper.app/Contents/MacOS/mw"
BGUTIL_VERSION = "2.0.2"
BGUTIL_SERVER_HOME = os.path.expanduser(
    "~/Library/Application Support/Magpie/tools/bgutil-ytdlp-pot-provider/server")


def ytdlp_plugin_dirs() -> List[str]:
    xdg = os.environ.get("XDG_CONFIG_HOME") or "~/.config"
    return [os.path.join(os.path.expanduser(xdg), "yt-dlp", "plugins"),
            os.path.expanduser("~/.yt-dlp/plugins")]


YTDLP_PLUGIN_DIRS = ytdlp_plugin_dirs()


def _executable(path: str) -> bool:
    return os.path.isfile(path) and os.access(path, os.X_OK)


def find_tool(name: str, path_env: Optional[str] = None, known_dirs=None,
              mw_path: Optional[str] = None) -> Optional[str]:
    """The first executable named `name`: PATH first, then the known folders."""
    if path_env is None:
        path_env = os.environ.get("PATH", "")
    found = shutil.which(name, path=path_env)
    if found:
        return found
    dirs = KNOWN_DIRS if known_dirs is None else known_dirs
    for d in dirs:
        cand = os.path.join(os.path.expanduser(d), name)
        if _executable(cand):
            return cand
    if name == "mw":
        cand = mw_path if mw_path is not None else MW_PATH
        if _executable(cand):
            return cand
    return None


def is_homebrew_install(path: str) -> bool:
    return "/Cellar/" in os.path.realpath(path)
