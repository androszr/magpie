"""Plain word search over the notes. No AI, no network, no outside program."""
from __future__ import annotations

import re
from pathlib import Path
from typing import List, NamedTuple

from magpie import kb_index

LINE_MAX = 160
_BLOCK = re.compile(r"<!-- magpie:topics:start.*?<!-- magpie:topics:end[^\n]*", re.S)


class Hit(NamedTuple):
    title: str
    path: str
    hits: int
    line: str


def _searchable(path: Path):
    """(title, body text) with front matter and the topics block left out."""
    try:
        text = path.read_text(encoding="utf-8", errors="replace")
    except OSError:
        return None
    meta = kb_index.read_note(path)
    _, body = kb_index.split_front_matter(text)
    body = _BLOCK.sub("", body)
    return meta.title, body


def search(kb_dir, terms, limit: int = 20) -> List[Hit]:
    wanted = [t.lower() for t in " ".join(terms).split()]
    if not wanted:
        return []
    kb = Path(kb_dir)
    files = sorted((kb / "notes").glob("*.md")) if (kb / "notes").is_dir() else []
    if (kb / "baseline.md").is_file():
        files.append(kb / "baseline.md")
    scored = []
    for f in files:
        got = _searchable(f)
        if got is None:
            continue
        title, body = got
        hay = ("%s\n%s" % (title, body)).lower()
        counts = [hay.count(t) for t in wanted]
        if not all(counts):
            continue
        line = ""
        for raw in body.split("\n"):
            if any(t in raw.lower() for t in wanted):
                line = raw.strip()[:LINE_MAX]
                break
        ingested = kb_index.read_note(f).ingested if f.parent.name == "notes" else ""
        scored.append((sum(counts), ingested, str(f), Hit(title, str(f.resolve()), sum(counts), line)))
    scored.sort(key=lambda r: r[2])
    scored.sort(key=lambda r: r[1], reverse=True)
    scored.sort(key=lambda r: r[0], reverse=True)
    return [r[3] for r in scored[:max(limit, 0)]]
