"""Plain word search over the notes. No AI, no network, no outside program."""
from __future__ import annotations

import re
import sqlite3
from pathlib import Path
from typing import Any, Dict, List, NamedTuple, Optional, Tuple

from magpie import entities, kb_db, kb_index

LINE_MAX = 160
# every generated block (topics, related): other notes' titles are not this note's text
_BLOCK = re.compile(r"<!-- magpie:([a-z]+):start.*?<!-- magpie:\1:end[^\n]*", re.S)


class Hit(NamedTuple):
    title: str
    path: str
    hits: int
    line: str


def _searchable(path: Path):
    """(title, body text) with front matter and the generated blocks left out."""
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


# ---------------------------------------------------------------- filters, shared by both backends

FILTER_KEYS = ("topic", "kind", "vendor", "model", "tool", "tag", "baseline", "since")


def clean_filters(raw: Dict[str, Any]) -> Dict[str, Any]:
    return {k: raw[k] for k in FILTER_KEYS if raw.get(k)}


def matches(meta, filters: Dict[str, Any], is_baseline: bool = False) -> bool:
    """The same rules the index applies in SQL, applied to a note read from its front matter."""
    f = filters or {}
    kind = "baseline" if is_baseline else meta.kind
    if f.get("topic") and f["topic"] not in meta.topics:
        return False
    if f.get("kind") and kind != f["kind"]:
        return False
    for flag, names in (("vendor", meta.vendors), ("model", meta.models),
                        ("tool", meta.tools), ("tag", meta.tags)):
        if f.get(flag):
            want = entities.entity_key(f[flag])
            if not any(entities.entity_key(n) == want for n in names):
                return False
    if f.get("baseline") and meta.baseline != f["baseline"]:
        return False
    if f.get("since") and not (meta.ingested and meta.ingested >= f["since"]):
        return False
    return True


# ---------------------------------------------------------------- find

class Found(NamedTuple):
    title: str
    path: str
    hits: int
    line: str
    score: Optional[float]
    ingested: str
    kind: str
    topics: List[str]


class SearchReport(NamedTuple):
    backend: str
    hits: List[Found]
    loose_only: bool = False


def _scan_find(kb_dir, terms, filters, limit) -> SearchReport:
    out: List[Found] = []
    for h in search(kb_dir, terms, 10 ** 9):
        p = Path(h.path)
        is_base = p.name == "baseline.md" and p.parent.resolve() == Path(kb_dir).resolve()
        meta = kb_index.read_note(p)
        if not matches(meta, filters, is_base):
            continue
        out.append(Found(h.title, h.path, h.hits, h.line, None, "" if is_base else meta.ingested,
                         "baseline" if is_base else meta.kind, list(meta.topics)))
        if len(out) >= max(limit, 0):
            break
    return SearchReport("scan", out)


def find(kb_dir, terms, filters=None, limit: int = 20) -> SearchReport:
    """Ask the index first; when it cannot answer, the plain scan does."""
    filters = clean_filters(filters or {})
    kb = Path(str(kb_dir))
    try:
        conn = kb_db.open_index(kb)
        try:
            kb_db.refresh(kb, conn)
            found = kb_db.search(conn, terms, filters, limit)
            words = kb_db._word_tokens(terms)
            hits: List[Found] = []
            for f in found:
                path = (kb / f.rel_path)
                n, line = kb_db.match_line_and_hits(path, f.title, words, f.loose)
                hits.append(Found(f.title, str(path.resolve()), n, line, f.score, f.ingested,
                                  f.kind, kb_db.topics_of(conn, f.rel_path)))
        finally:
            conn.close()
        return SearchReport("fts", hits, bool(found) and all(f.loose for f in found))
    except (kb_db.IndexUnavailable, sqlite3.Error):
        return _scan_find(kb_dir, terms, filters, limit)


def library(kb_dir) -> Tuple[str, List[kb_index.NoteMeta]]:
    """(backend, every note newest first) for `list` and `facets`."""
    kb = Path(str(kb_dir))
    try:
        conn = kb_db.open_index(kb)
        try:
            kb_db.refresh(kb, conn)
            return "fts", kb_db.all_metas(conn)
        finally:
            conn.close()
    except (kb_db.IndexUnavailable, sqlite3.Error):
        metas = kb_index.list_notes(kb)
        metas.sort(key=lambda n: n.rel_path)
        metas.sort(key=lambda n: n.ingested, reverse=True)
        return "scan", metas
