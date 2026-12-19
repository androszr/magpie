"""The only module that imports subprocess: every outside program goes through here."""
from __future__ import annotations

import shutil
import subprocess
from typing import Callable, Optional

TimeoutExpired = subprocess.TimeoutExpired
Runner = Callable[..., "subprocess.CompletedProcess"]


class ToolError(Exception):
    def __init__(self, reason: str):
        super().__init__(reason)
        self.reason = reason


def default_runner(argv, *, input=None, timeout=None, env=None, cwd=None):
    return subprocess.run(
        list(argv),
        input=input,
        capture_output=True,
        text=True,
        timeout=timeout,
        env=env,
        cwd=cwd,
        check=False,
    )


def which(name: str) -> Optional[str]:
    return shutil.which(name)


def quiet_runner(argv, *, input=None, timeout=None, env=None):
    """Like default_runner, but the child never reads the terminal's stdin."""
    return subprocess.run(
        list(argv),
        stdin=subprocess.DEVNULL,
        capture_output=True,
        text=True,
        timeout=timeout,
        env=env,
        check=False,
    )
