"""Related notes from shared facts only: deterministic, explainable, cheap.

Two notes are related when they share a vendor, a model, a tool or a tag; rare
facts count more than common ones. Topics add a little but never relate two
notes on their own. The same link filed twice is flagged as a duplicate.
"""
from __future__ import annotations

import math
import sqlite3
from typing import Dict, List, NamedTuple, Set, Tuple

WEIGHTS = {"vendor": 3.0, "model": 3.0, "tool": 3.0, "tag": 2.0}
TOPIC_WEIGHT = 0.5
KIND_ORDER = {"vendor": 0, "model": 1, "tool": 2, "tag": 3}


class Related(NamedTuple):
    title: str
    path: str  # relative to the knowledge base folder
    score: float
    shared: List[str]
    duplicate: bool
    names: List[str] = []  # the shared names alone, for the note's block


def related(conn: sqlite3.Connection, rel_path: str, limit: int = 8) -> List[Related]:
    me = conn.execute("SELECT id, source_key, kind FROM notes WHERE rel_path=?",
                      (rel_path,)).fetchone()
    if not me or me[2] == "baseline":
        return []
    my_id, my_source = me[0], me[1] or ""
    total = conn.execute("SELECT count(*) FROM notes WHERE kind != 'baseline'").fetchone()[0]
    facts = conn.execute("SELECT kind, key, name FROM note_facts WHERE note_id=?",
                         (my_id,)).fetchall()
    score: Dict[int, float] = {}
    shared: Dict[int, List[Tuple[str, str]]] = {}
    for kind, key, name in facts:
        holders = [r[0] for r in conn.execute(
            "SELECT DISTINCT f.note_id FROM note_facts f JOIN notes n ON n.id=f.note_id "
            "WHERE f.kind=? AND f.key=? AND n.kind != 'baseline'", (kind, key))]
        df = len(holders)
        weight = WEIGHTS.get(kind, 1.0) * math.log(1.0 + float(total) / max(df, 1))
        for nid in holders:
            if nid == my_id:
                continue
            score[nid] = score.get(nid, 0.0) + weight
            shared.setdefault(nid, []).append((kind, name))
    duplicates: Set[int] = set()
    if my_source:
        duplicates = {r[0] for r in conn.execute(
            "SELECT id FROM notes WHERE source_key=? AND id != ? AND kind != 'baseline'",
            (my_source, my_id))}
    candidates = set(score) | duplicates
    if not candidates:
        return []
    mine = {r[0] for r in conn.execute("SELECT topic FROM note_topics WHERE note_id=?", (my_id,))}
    rows = []
    for nid in candidates:
        title, path, ingested = conn.execute(
            "SELECT title, rel_path, ingested FROM notes WHERE id=?", (nid,)).fetchone()
        theirs = {r[0] for r in conn.execute(
            "SELECT topic FROM note_topics WHERE note_id=?", (nid,))}
        total_score = score.get(nid, 0.0) + TOPIC_WEIGHT * len(mine & theirs)
        pairs = sorted(shared.get(nid, []), key=lambda p: (KIND_ORDER.get(p[0], 9), p[1].casefold()))
        rows.append((nid in duplicates, round(total_score, 3), ingested or "", path, title, pairs))
    rows.sort(key=lambda r: r[3])
    rows.sort(key=lambda r: r[2], reverse=True)
    rows.sort(key=lambda r: r[1], reverse=True)
    rows.sort(key=lambda r: r[0], reverse=True)
    return [Related(r[4], r[3], r[1], ["%s:%s" % p for p in r[5]], r[0], [p[1] for p in r[5]])
            for r in rows[:max(limit, 0)]]
