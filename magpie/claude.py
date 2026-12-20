"""The one door to the Mac's own `claude -p` CLI (never an API key or SDK)."""
from __future__ import annotations

import json
import os
import re
import tempfile
from dataclasses import dataclass
from typing import Any, Dict

from magpie.tools import TimeoutExpired, default_runner

REASONS = ("missing", "timeout", "exit_nonzero", "bad_output", "is_error", "limit")

# The CLI's own refusal when the person's usage or rate limit is reached, e.g.
# "You've hit your 5-hour limit · resets 6:10pm (Europe/Warsaw)" (a 429). Read only from an
# answer the CLI marked as an error; a plain-text refusal needs the stricter pattern.
_LIMIT_TEXT = re.compile(r"hit your [^\n]{0,40}limit|usage limit|rate limit", re.I)
_LIMIT_PLAIN = re.compile(r"hit your [^\n]{0,40}limit|usage limit reached", re.I)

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


# Every child reads untrusted text, so it loads no user, project or local settings: no
# permission rules, extra directories, permission mode, hooks or settings `env` from the
# person's own Claude setup. --restricted also confines the file tools to the working
# folder and the --add-dir folders and removes the code-running tools. --strict-mcp-config
# keeps user MCP servers out and --permission-prompts none means nobody answers a prompt.
# Not --bare: it skips the keychain read and would break the Mac's own sign-in. Keep this
# before the variadic --tools / --add-dir flags so the empty value stays attached to
# --setting-sources.
ISOLATION_FLAGS = ("--setting-sources", "", "--restricted", "--strict-mcp-config",
                   "--permission-prompts", "none")


class SubprocessClaude:
    def __init__(self, executable="claude", runner=default_runner):
        self.executable = executable
        self.runner = runner

    def argv(self, add_dirs=(), no_tools=False):
        argv = [self.executable, "-p", "--output-format", "json", *ISOLATION_FLAGS]
        argv += ["--tools", ""] if no_tools else ["--tools", "Read"]
        for d in add_dirs:
            argv += ["--add-dir", str(d)]
        return argv

    def run(self, prompt, *, add_dirs=(), timeout=900, cwd=None,
            no_tools=False) -> ClaudeResult:
        """For untrusted text. The child always starts in an empty folder: the caller's
        `cwd`, or one made and removed here."""
        if cwd is None:
            with tempfile.TemporaryDirectory(prefix="magpie-claude-") as tmp:
                return self._run(prompt, add_dirs, timeout, tmp, no_tools)
        return self._run(prompt, add_dirs, timeout, cwd, no_tools)

    def _run(self, prompt, add_dirs, timeout, cwd, no_tools) -> ClaudeResult:
        try:
            proc = self.runner(self.argv(add_dirs, no_tools), input=prompt,
                               timeout=timeout, env=child_env(), cwd=str(cwd))
        except FileNotFoundError:
            raise ClaudeError("missing")
        except TimeoutExpired:
            raise ClaudeError("timeout")
        try:
            raw = json.loads(proc.stdout)
        except (ValueError, TypeError):
            raw = None
        if proc.returncode != 0:
            plain = raw is None and bool(_LIMIT_PLAIN.search(
                ((proc.stdout or "") + "\n" + (proc.stderr or ""))[:2000]))
            raise ClaudeError("limit" if is_limit(raw) or plain else "exit_nonzero")
        if not isinstance(raw, dict):
            raise ClaudeError("bad_output")
        if raw.get("is_error") is True:
            raise ClaudeError("limit" if is_limit(raw) else "is_error")
        text = raw.get("result")
        if not isinstance(text, str):
            raise ClaudeError("bad_output")
        return ClaudeResult(text=text, raw=raw)


def is_limit(raw: Any) -> bool:
    """True when the child's JSON answer is the usage or rate limit refusal: a 429, or an answer
    marked is_error whose text says so."""
    if not isinstance(raw, dict):
        return False
    if raw.get("api_error_status") == 429:
        return True
    if raw.get("is_error") is not True:
        return False
    text = raw.get("result")
    return isinstance(text, str) and bool(_LIMIT_TEXT.search(text))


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
