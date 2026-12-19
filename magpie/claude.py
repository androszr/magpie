"""The one door to the Mac's own `claude -p` CLI (never an API key or SDK)."""
from __future__ import annotations

import json
import os
from dataclasses import dataclass
from typing import Any, Dict

from magpie.tools import TimeoutExpired, default_runner

REASONS = ("missing", "timeout", "exit_nonzero", "bad_output", "is_error")

STRIPPED_ENV = (
    "ANTHROPIC_API_KEY",
    "ANTHROPIC_AUTH_TOKEN",
    "ANTHROPIC_BASE_URL",
    "CLAUDE_CODE_USE_BEDROCK",
    "CLAUDE_CODE_USE_VERTEX",
)


class ClaudeError(Exception):
    def __init__(self, reason: str):
        super().__init__(reason)
        self.reason = reason


@dataclass
class ClaudeResult:
    text: str
    raw: Dict[str, Any]


def child_env():
    return {k: v for k, v in os.environ.items() if k not in STRIPPED_ENV}


class SubprocessClaude:
    def __init__(self, executable="claude", runner=default_runner):
        self.executable = executable
        self.runner = runner

    def argv(self, add_dirs=(), no_tools=False):
        argv = [self.executable, "-p", "--output-format", "json"]
        if no_tools:
            # no built-in tools, no MCP servers from user config, nobody to answer a prompt
            argv += ["--tools", "", "--strict-mcp-config", "--permission-prompts", "none"]
        else:
            # Read only, and only inside the working folder and --add-dir folders: no bare
            # allow rule (it would open every file on the Mac), no user MCP servers.
            argv += ["--tools", "Read", "--strict-mcp-config", "--permission-prompts", "none"]
        for d in add_dirs:
            argv += ["--add-dir", str(d)]
        return argv

    def run(self, prompt, *, add_dirs=(), timeout=900, cwd=None,
            no_tools=False) -> ClaudeResult:
        """cwd and no_tools are for untrusted text: an empty folder, no tools at all."""
        extra = {"cwd": str(cwd)} if cwd is not None else {}
        try:
            proc = self.runner(self.argv(add_dirs, no_tools), input=prompt,
                               timeout=timeout, env=child_env(), **extra)
        except FileNotFoundError:
            raise ClaudeError("missing")
        except TimeoutExpired:
            raise ClaudeError("timeout")
        if proc.returncode != 0:
            raise ClaudeError("exit_nonzero")
        try:
            raw = json.loads(proc.stdout)
        except (ValueError, TypeError):
            raise ClaudeError("bad_output")
        if not isinstance(raw, dict):
            raise ClaudeError("bad_output")
        if raw.get("is_error") is True:
            raise ClaudeError("is_error")
        text = raw.get("result")
        if not isinstance(text, str):
            raise ClaudeError("bad_output")
        return ClaudeResult(text=text, raw=raw)


def extract_json(text: str) -> Dict[str, Any]:
    """Return the first JSON object in text, tolerating fences and prose."""
    decoder = json.JSONDecoder()
    if not isinstance(text, str):
        raise ClaudeError("bad_output")
    pos = text.find("{")
    while pos != -1:
        try:
            obj, _ = decoder.raw_decode(text[pos:])
        except ValueError:
            obj = None
        if isinstance(obj, dict):
            return obj
        pos = text.find("{", pos + 1)
    raise ClaudeError("bad_output")
