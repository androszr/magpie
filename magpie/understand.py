"""Turn extracted text into a validated understanding, via the Mac's claude CLI."""
from __future__ import annotations

import re
import tempfile
from dataclasses import dataclass, field
from typing import Any, Dict, List, Tuple

from magpie import prompts
from magpie.claude import ClaudeError, extract_json
from magpie.kb import TOPICS

MAX_CLAUDE_CHARS = 300_000
CLAUDE_TIMEOUT = 300
START = "<<<ARTICLE_TEXT_START>>>"
END = "<<<ARTICLE_TEXT_END>>>"


class UnderstandError(Exception):
    def __init__(self, reason: str):
        super().__init__(reason)
        self.reason = reason


@dataclass
class Understanding:
    title: str
    summary: str
    why_it_matters: str
    key_points: List[str]
    topics: List[str]
    warnings: List[str] = field(default_factory=list)


def fit_text(text: str) -> Tuple[str, bool, int]:
    """Whole text up to MAX_CLAUDE_CHARS; beyond it, cut at the last paragraph break."""
    total = len(text)
    if total <= MAX_CLAUDE_CHARS:
        return text, False, total
    cut = text.rfind("\n\n", 0, MAX_CLAUDE_CHARS)
    if cut <= 0:
        cut = MAX_CLAUDE_CHARS
    return text[:cut].rstrip(), True, total


def _defang(s: str) -> str:
    """No run of two or more '<' may sit in front of a marker name."""
    return re.sub(r"<{2,}(?=ARTICLE_TEXT_)", "<<", s)


def build_prompt(text: str, meta: Dict[str, Any], kind: str, error: str = "") -> str:
    topics = "\n".join("  - %s" % t for t in TOPICS)
    head = prompts.load("mission.md").rstrip() + "\n\n" + prompts.load("understand.md") \
        .replace("@@TOPICS@@", topics).replace("@@START@@", START).replace("@@END@@", END)
    lines = ["Kind: %s" % kind]
    for label, key in (("Detected title", "title"), ("Author", "author"),
                       ("Published", "published"), ("Site", "site")):
        if meta.get(key):
            lines.append("%s: %s" % (label, _defang(" ".join(str(meta[key]).split()))))
    safe = _defang(text)
    out = head.rstrip() + "\n\n" + "\n".join(lines) + "\n\n" + START + "\n" + safe + "\n" + END + "\n"
    if error:
        out += ("\nYour previous answer was not valid: %s. Reply with the JSON object only.\n" % error)
    return out


def _clean_line(s: str) -> str:
    return re.sub(r"\s+", " ", re.sub(r"[\x00-\x1f\x7f]", " ", s)).strip()


def _points(value: Any) -> List[str]:
    if isinstance(value, str):
        value = re.split(r"\n+", value)
    if not isinstance(value, list):
        return []
    out = []
    for item in value:
        if isinstance(item, str):
            item = re.sub(r"^\s*(?:[-*\u2022]|\d+[.)])\s*", "", item).strip()
            if item:
                out.append(item)
    return out[:12]


def _validate(obj: Dict[str, Any], meta: Dict[str, Any]) -> Understanding:
    warnings: List[str] = []
    summary = obj.get("summary")
    why = obj.get("why_it_matters")
    if not isinstance(summary, str) or not summary.strip():
        raise ValueError("summary is empty")
    if not isinstance(why, str) or not why.strip():
        raise ValueError("why_it_matters is empty")
    points = _points(obj.get("key_points"))
    if not points:
        raise ValueError("key_points is empty")
    raw_topics = obj.get("topics")
    if isinstance(raw_topics, str):
        raw_topics = [raw_topics]
    topics: List[str] = []
    dropped = False
    for t in raw_topics if isinstance(raw_topics, list) else []:
        slug = re.sub(r"[\s_]+", "-", str(t).strip().lower())
        if slug in TOPICS:
            if slug not in topics:
                topics.append(slug)
        else:
            dropped = True
    if dropped:
        warnings.append("topic_dropped")
    if not topics:
        warnings.append("no_topics")
    title = obj.get("title")
    title = _clean_line(title) if isinstance(title, str) else ""
    if not title:
        title = _clean_line(str(meta.get("title") or meta.get("site") or "Untitled"))
    return Understanding(title, summary.strip(), why.strip(), points, topics, warnings)


def understand(text: str, meta: Dict[str, Any], *, kind: str, claude) -> Understanding:
    error = ""
    warnings: List[str] = []
    for attempt in (0, 1):
        prompt = build_prompt(text, meta, kind, error)
        with tempfile.TemporaryDirectory(prefix="magpie-claude-") as cwd:
            try:
                res = claude.run(prompt, timeout=CLAUDE_TIMEOUT, cwd=cwd, no_tools=True)
            except ClaudeError:
                raise UnderstandError("claude_failed")
        try:
            result = _validate(extract_json(res.text), meta)
            result.warnings = warnings + result.warnings
            return result
        except (ClaudeError, ValueError) as e:
            error = "unreadable JSON" if isinstance(e, ClaudeError) else str(e)
            if attempt == 0:
                warnings.append("claude_retried")
    raise UnderstandError("invalid_claude_output")
