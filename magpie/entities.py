"""Names a note talks about (vendors, models, tools) and its tags: pure, tolerant helpers.

Nothing here runs a tool or touches the network. A slip in any of these facts
must never stop a note from being filed, so every function answers an empty
result for input it cannot use.
"""
from __future__ import annotations

import re
import unicodedata
from collections import Counter
from pathlib import Path
from typing import Any, Dict, List, Optional

from magpie import kb, kb_index

KINDS = ("vendors", "models", "tools")
MAX_NAME = 60
MAX_TAG = 30


def entity_key(name: str) -> str:
    """Case, accents, spaces and punctuation folded away: 'GPT-5' and 'gpt 5' match."""
    text = unicodedata.normalize("NFKD", str(name or ""))
    text = "".join(c for c in text if not unicodedata.combining(c))
    text = text.replace("\u0142", "l").replace("\u0141", "L").casefold()
    return "".join(c for c in text if c.isalnum())


def _strings(value: Any) -> List[str]:
    if isinstance(value, str):
        value = [value]
    if not isinstance(value, list):
        return []
    return [v for v in value if isinstance(v, str)]


def clean_names(value: Any, cap: int = 12) -> List[str]:
    out: List[str] = []
    seen = set()
    for raw in _strings(value):
        if "\n" in raw or "\r" in raw:
            continue
        name = " ".join(raw.split())
        if not name or len(name) > MAX_NAME or "<" in name or ">" in name:
            continue
        key = entity_key(name)
        if not key or key in seen:
            continue
        seen.add(key)
        out.append(name)
    return out[:cap]


def clean_tags(value: Any, cap: int = 8) -> List[str]:
    out: List[str] = []
    for raw in _strings(value):
        tag = kb.slugify(" ".join(raw.split()))
        if tag == "untitled" or len(tag) > MAX_TAG or tag in out:
            continue
        out.append(tag)
    return out[:cap]


def canonicalise(names: List[str], known: Any) -> List[str]:
    """Each name takes the spelling already used in the knowledge base, when one matches."""
    spelled: Dict[str, str] = {}
    for k in known if isinstance(known, (list, tuple)) else []:
        if isinstance(k, str) and entity_key(k):
            spelled.setdefault(entity_key(k), k)
    out: List[str] = []
    for n in names:
        use = spelled.get(entity_key(n), n)
        if use not in out:
            out.append(use)
    return out


def known_names(kb_dir, limit: int = 50) -> Dict[str, List[str]]:
    """The most used spellings per kind across notes/*.md. Deterministic; never raises."""
    counts = {k: Counter() for k in KINDS}
    try:
        files = sorted(Path(str(kb_dir), "notes").glob("*.md"))
    except (OSError, TypeError):
        files = []
    for path in files:
        if path.name.startswith(".") or kb.is_transcript(path.name) or kb.is_source(path.name):
            continue
        try:
            with open(str(path), "r", encoding="utf-8", errors="replace") as fh:
                head = fh.read(16384)
            front, _ = kb_index.split_front_matter(head)
        except (OSError, ValueError):
            continue
        for kind in KINDS:
            for name in clean_names(front.get(kind), cap=100):
                counts[kind][name] += 1
    return {kind: [n for n, _ in sorted(c.items(), key=lambda kv: (-kv[1], kv[0]))][:limit]
            for kind, c in counts.items()}


def read_baseline(kb_dir) -> Optional[str]:
    """The text of <kb_dir>/baseline.md, or None when it is missing or unreadable."""
    try:
        text = Path(str(kb_dir), "baseline.md").read_text(encoding="utf-8", errors="replace")
    except (OSError, TypeError):
        return None
    return text if text.strip() else None
