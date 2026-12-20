"""The search index: a derived, disposable SQLite FTS5 file kept outside the knowledge base.

The notes are the truth. The index is rebuilt from them whenever it is missing,
damaged or out of date, and when it cannot be used at all the plain scan in
`magpie.search` answers instead. Ordinary code only: no AI, no network, no
outside program.
"""
from __future__ import annotations

import hashlib
import os
import re
import sqlite3
import time
from pathlib import Path
from typing import Any, Dict, List, NamedTuple, Optional, Tuple

from magpie import chunks as chunks_mod
from magpie import entities, kb_index, links, textfold
from magpie.analytics import track
from magpie import topics as topics_mod

# 2: source_key drops secret and tracking parameters, so rows keyed by the old rule are rebuilt.
# 3: notes gain channel and duration_seconds, so a version-2 index (without them) is rebuilt.
SCHEMA_VERSION = 3
BUSY_TIMEOUT = 5.0
TOKENIZER = "porter unicode61 remove_diacritics 2"
WEIGHTS = (8.0, 6.0, 4.0, 1.0)  # title, names, summary, body
LINE_MAX = 160
FACT_KINDS = ("vendor", "model", "tool", "tag")
_BLOCKS = re.compile(r"^<!-- magpie:([a-z]+):start.*?^<!-- magpie:\1:end[^\n]*\n?", re.S | re.M)

_SCHEMA = [
    """CREATE TABLE IF NOT EXISTS notes(
        id INTEGER PRIMARY KEY, rel_path TEXT UNIQUE, title TEXT, source TEXT, source_key TEXT,
        kind TEXT, ingested TEXT, summary TEXT, baseline TEXT, size INTEGER, mtime_ns INTEGER,
        channel TEXT, duration_seconds INTEGER)""",
    "CREATE TABLE IF NOT EXISTS note_topics(note_id INTEGER, topic TEXT)",
    "CREATE INDEX IF NOT EXISTS note_topics_note ON note_topics(note_id)",
    "CREATE TABLE IF NOT EXISTS note_facts(note_id INTEGER, kind TEXT, key TEXT, name TEXT)",
    "CREATE INDEX IF NOT EXISTS note_facts_note ON note_facts(note_id)",
    "CREATE INDEX IF NOT EXISTS note_facts_key ON note_facts(kind, key)",
    "CREATE VIRTUAL TABLE IF NOT EXISTS notes_fts USING fts5(title, names, summary, body, "
    "tokenize='%s')" % TOKENIZER,
    "CREATE TABLE IF NOT EXISTS side_files(rel_path TEXT PRIMARY KEY, note_id INTEGER, "
    "size INTEGER, mtime_ns INTEGER)",
    "CREATE TABLE IF NOT EXISTS chunks(id INTEGER PRIMARY KEY, note_id INTEGER, rel_path TEXT, "
    "seq INTEGER, label TEXT, text TEXT)",
    "CREATE INDEX IF NOT EXISTS chunks_note ON chunks(note_id)",
    "CREATE VIRTUAL TABLE IF NOT EXISTS chunks_fts USING fts5(text, tokenize='%s')" % TOKENIZER,
]


class IndexUnavailable(Exception):
    """The index cannot be used right now; the caller falls back to the plain scan."""

    def __init__(self, reason: str):
        Exception.__init__(self, reason)
        self.reason = reason


class RefreshReport(NamedTuple):
    mode: str
    notes: int
    changed: int
    removed: int
    chunks: int


class Found(NamedTuple):
    rel_path: str
    title: str
    ingested: str
    kind: str
    score: float
    loose: bool


# ---------------------------------------------------------------- the file

def index_dir() -> Path:
    env = os.environ.get("MAGPIE_INDEX_DIR")
    if env:
        return Path(env).expanduser()
    return Path("~/Library/Application Support/Magpie/index").expanduser()


def index_path(kb_dir) -> Path:
    resolved = str(Path(str(kb_dir)).expanduser().resolve())
    digest = hashlib.sha1(resolved.encode("utf-8")).hexdigest()[:16]
    return index_dir() / ("%s.sqlite" % digest)


def has_fts5() -> bool:
    try:
        conn = sqlite3.connect(":memory:")
        try:
            conn.execute("CREATE VIRTUAL TABLE t USING fts5(x, tokenize='%s')" % TOKENIZER)
        finally:
            conn.close()
        return True
    except sqlite3.Error:
        return False


def _remove_files(path: Path) -> None:
    for suffix in ("", "-wal", "-shm"):
        try:
            os.unlink(str(path) + suffix)
        except OSError:
            pass


def _locked(e: sqlite3.Error) -> bool:
    msg = str(e).lower()
    return isinstance(e, sqlite3.OperationalError) and ("locked" in msg or "busy" in msg)


def _fail(reason: str) -> IndexUnavailable:
    track("kb_index_failed", {"reason": reason})
    return IndexUnavailable(reason)


def _open_once(path: Path) -> Optional[sqlite3.Connection]:
    """A ready connection, or None when the file must be replaced."""
    conn = sqlite3.connect(str(path), timeout=BUSY_TIMEOUT, isolation_level=None)
    try:
        try:
            conn.execute("PRAGMA journal_mode=WAL").fetchall()
        except sqlite3.OperationalError as e:
            if _locked(e):
                raise
        version = conn.execute("PRAGMA user_version").fetchone()[0]
        if version == SCHEMA_VERSION:
            ok = conn.execute("PRAGMA quick_check").fetchone()
            if ok and ok[0] == "ok":
                return conn
        elif version == 0:
            tables = conn.execute("SELECT count(*) FROM sqlite_master").fetchone()[0]
            if tables == 0:
                conn.execute("BEGIN IMMEDIATE")
                for stmt in _SCHEMA:
                    conn.execute(stmt)
                conn.execute("PRAGMA user_version = %d" % SCHEMA_VERSION)
                conn.execute("COMMIT")
                return conn
        conn.close()
        return None
    except BaseException:
        conn.close()
        raise


def open_index(kb_dir) -> sqlite3.Connection:
    if os.environ.get("MAGPIE_FORCE_SCAN") == "1":
        raise IndexUnavailable("forced")
    if not has_fts5():
        raise _fail("no_fts5")
    path = index_path(kb_dir)
    try:
        path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    except OSError:
        raise _fail("write_error")
    replaced = False
    for _ in range(3):
        try:
            conn = _open_once(path)
        except sqlite3.Error as e:
            if _locked(e):
                raise _fail("locked")
            conn = None
        except OSError:
            raise _fail("write_error")
        if conn is not None:
            return conn
        if replaced:
            break
        replaced = True
        track("kb_index_failed", {"reason": "corrupt"})
        _remove_files(path)
    raise IndexUnavailable("corrupt")


# ---------------------------------------------------------------- reading the notes

def source_key(url: str) -> str:
    """The link lowercased, without scheme, 'www.', fragment and a trailing slash,
    with secret and tracking parameters removed (magpie.links)."""
    u = links.scrub_url((url or "").strip()).url.lower()
    u = re.sub(r"^[a-z][a-z0-9+.-]*://", "", u)
    u = u.split("#", 1)[0]
    if u.startswith("www."):
        u = u[4:]
    return u.rstrip("/")


def _body_text(text: str) -> str:
    _, body = kb_index.split_front_matter(text)
    return _BLOCKS.sub("", body)


def _facts(meta) -> List[Tuple[str, str, str]]:
    out: List[Tuple[str, str, str]] = []
    seen = set()
    for kind, names in (("vendor", meta.vendors), ("model", meta.models),
                        ("tool", meta.tools), ("tag", meta.tags)):
        for name in names:
            key = entities.entity_key(name)
            if key and (kind, key) not in seen:
                seen.add((kind, key))
                out.append((kind, key, name))
    return out


def _disk_state(kb: Path):
    """(notes, sides) as {rel_path: (size, mtime_ns)}; sides only for notes on disk."""
    notes: Dict[str, Tuple[int, int]] = {}
    sides: Dict[str, Tuple[int, int]] = {}
    folder = kb / "notes"
    names: List[str] = []
    try:
        names = sorted(os.listdir(str(folder)))
    except OSError:
        pass
    wanted = []
    for name in names:
        if name.startswith(".") or not name.endswith(".md"):
            continue
        wanted.append(("notes/" + name, folder / name))
    if (kb / "baseline.md").is_file():
        wanted.append(("baseline.md", kb / "baseline.md"))
    for rel, p in wanted:
        try:
            st = p.stat()
        except OSError:
            continue
        if not p.is_file():
            continue
        side = rel.endswith((".source.md", ".transcript.md"))
        (sides if side else notes)[rel] = (st.st_size, st.st_mtime_ns)
    sides = {r: v for r, v in sides.items() if _side_owner(r) in notes}
    return notes, sides


def _side_owner(rel: str) -> str:
    for suffix in (".source.md", ".transcript.md"):
        if rel.endswith(suffix):
            return rel[:-len(suffix)] + ".md"
    return rel


def _store_note(conn: sqlite3.Connection, kb: Path, rel: str, size: int, mtime_ns: int) -> None:
    path = kb / rel
    meta = kb_index.read_note(path)
    try:
        text = path.read_text(encoding="utf-8", errors="replace")
    except OSError:
        text = ""
    is_base = rel == "baseline.md"
    kind = "baseline" if is_base else meta.kind
    row = conn.execute("SELECT id FROM notes WHERE rel_path=?", (rel,)).fetchone()
    values = (meta.title, meta.source, source_key(meta.source), kind, meta.ingested, meta.summary,
              meta.baseline, size, mtime_ns, meta.channel, meta.duration_seconds)
    if row:
        nid = row[0]
        conn.execute("UPDATE notes SET title=?, source=?, source_key=?, kind=?, ingested=?, "
                     "summary=?, baseline=?, size=?, mtime_ns=?, channel=?, duration_seconds=? WHERE id=?", values + (nid,))
        conn.execute("DELETE FROM note_topics WHERE note_id=?", (nid,))
        conn.execute("DELETE FROM note_facts WHERE note_id=?", (nid,))
        conn.execute("DELETE FROM notes_fts WHERE rowid=?", (nid,))
    else:
        cur = conn.execute("INSERT INTO notes(title, source, source_key, kind, ingested, summary, "
                           "baseline, size, mtime_ns, channel, duration_seconds, rel_path) "
                           "VALUES(?,?,?,?,?,?,?,?,?,?,?,?)",
                           values + (rel,))
        nid = cur.lastrowid
    for topic in meta.topics:
        conn.execute("INSERT INTO note_topics(note_id, topic) VALUES(?,?)", (nid, topic))
    facts = _facts(meta)
    for kind_, key, name in facts:
        conn.execute("INSERT INTO note_facts(note_id, kind, key, name) VALUES(?,?,?,?)",
                     (nid, kind_, key, name))
    conn.execute("INSERT INTO notes_fts(rowid, title, names, summary, body) VALUES(?,?,?,?,?)",
                 (nid, textfold.fold(meta.title), textfold.fold("\n".join(f[2] for f in facts)),
                  textfold.fold(meta.summary), textfold.fold(_body_text(text))))


def _drop_chunks(conn: sqlite3.Connection, where: str, arg) -> None:
    conn.execute("DELETE FROM chunks_fts WHERE rowid IN (SELECT id FROM chunks WHERE %s)" % where,
                 (arg,))
    conn.execute("DELETE FROM chunks WHERE %s" % where, (arg,))


def _drop_note(conn: sqlite3.Connection, nid: int) -> None:
    conn.execute("DELETE FROM notes_fts WHERE rowid=?", (nid,))
    conn.execute("DELETE FROM note_topics WHERE note_id=?", (nid,))
    conn.execute("DELETE FROM note_facts WHERE note_id=?", (nid,))
    _drop_chunks(conn, "note_id=?", nid)
    conn.execute("DELETE FROM side_files WHERE note_id=?", (nid,))
    conn.execute("DELETE FROM notes WHERE id=?", (nid,))


def _store_side(conn: sqlite3.Connection, kb: Path, rel: str, size: int, mtime_ns: int) -> None:
    owner = conn.execute("SELECT id FROM notes WHERE rel_path=?", (_side_owner(rel),)).fetchone()
    if not owner:
        return
    _drop_chunks(conn, "rel_path=?", rel)
    try:
        text = (kb / rel).read_text(encoding="utf-8", errors="replace")
    except OSError:
        text = ""
    for c in chunks_mod.cut(text):
        cur = conn.execute("INSERT INTO chunks(note_id, rel_path, seq, label, text) "
                           "VALUES(?,?,?,?,?)", (owner[0], rel, c.seq, c.label, c.text))
        conn.execute("INSERT INTO chunks_fts(rowid, text) VALUES(?,?)",
                     (cur.lastrowid, textfold.fold(c.text)))
    conn.execute("INSERT OR REPLACE INTO side_files(rel_path, note_id, size, mtime_ns) "
                 "VALUES(?,?,?,?)", (rel, owner[0], size, mtime_ns))


def _counts(conn: sqlite3.Connection) -> Tuple[int, int]:
    n = conn.execute("SELECT count(*) FROM notes").fetchone()[0]
    c = conn.execute("SELECT count(*) FROM chunks").fetchone()[0]
    return n, c


def _bucket(n: int) -> str:
    return ("0" if n == 0 else "1-9" if n < 10 else "10-49" if n < 50
            else "50-499" if n < 500 else "500+")


def refresh(kb_dir, conn: sqlite3.Connection, mode: str = "incremental") -> RefreshReport:
    started = time.time()
    kb = Path(str(kb_dir))
    disk_notes, disk_sides = _disk_state(kb)
    stored_notes = {r[0]: (r[1], r[2], r[3]) for r in
                    conn.execute("SELECT rel_path, size, mtime_ns, id FROM notes")}
    stored_sides = {r[0]: (r[1], r[2]) for r in
                    conn.execute("SELECT rel_path, size, mtime_ns FROM side_files")}
    changed_notes = [r for r, v in disk_notes.items()
                     if r not in stored_notes or stored_notes[r][:2] != v]
    gone_notes = [r for r in stored_notes if r not in disk_notes]
    changed_sides = [r for r, v in disk_sides.items()
                     if r not in stored_sides or stored_sides[r] != v]
    gone_sides = [r for r in stored_sides if r not in disk_sides and
                  _side_owner(r) not in gone_notes]
    # a changed note keeps its chunks, but a side file whose note is new must be read
    new_notes = {r for r in changed_notes if r not in stored_notes}
    changed_sides = sorted(set(changed_sides) | {r for r in disk_sides
                                                 if _side_owner(r) in new_notes})
    if not (changed_notes or gone_notes or changed_sides or gone_sides):
        n, c = _counts(conn)
        return RefreshReport(mode, n, 0, 0, c)
    try:
        conn.execute("BEGIN IMMEDIATE")
        try:
            for rel in gone_notes:
                _drop_note(conn, stored_notes[rel][2])
            for rel in gone_sides:
                _drop_chunks(conn, "rel_path=?", rel)
                conn.execute("DELETE FROM side_files WHERE rel_path=?", (rel,))
            for rel in sorted(changed_notes):
                _store_note(conn, kb, rel, *disk_notes[rel])
            for rel in changed_sides:
                _store_side(conn, kb, rel, *disk_sides[rel])
            conn.execute("COMMIT")
        except BaseException:
            try:
                conn.execute("ROLLBACK")
            except sqlite3.Error:
                pass
            raise
    except sqlite3.OperationalError as e:
        if _locked(e):
            raise _fail("locked")
        raise _fail("write_error")
    except sqlite3.Error:
        raise _fail("write_error")
    n, c = _counts(conn)
    report = RefreshReport(mode, n, len(changed_notes) + len(changed_sides),
                           len(gone_notes) + len(gone_sides), c)
    track("kb_index_refreshed", {"mode": mode, "notes_bucket": _bucket(n),
                                 "changed_count": report.changed, "chunks_count": c,
                                 "duration_ms": int((time.time() - started) * 1000)})
    return report


def rebuild_all(kb_dir, conn: sqlite3.Connection) -> RefreshReport:
    try:
        conn.execute("BEGIN IMMEDIATE")
        for table in ("notes_fts", "chunks_fts", "chunks", "side_files", "note_topics",
                      "note_facts", "notes"):
            conn.execute("DELETE FROM %s" % table)
        conn.execute("COMMIT")
    except sqlite3.OperationalError as e:
        raise _fail("locked" if _locked(e) else "write_error")
    except sqlite3.Error:
        raise _fail("write_error")
    return refresh(kb_dir, conn, mode="full")


# ---------------------------------------------------------------- querying

def _word_tokens(raw_terms) -> List[str]:
    words: List[str] = []
    for t in raw_terms:
        words += textfold.terms(t)
    return words


def loose_prefix(word: str) -> str:
    return word if len(word) < 5 else word[:-2]


def filter_values(filters, key: str) -> List[str]:
    """The values asked for under one filter: a string is one value, a list is several."""
    raw = (filters or {}).get(key)
    if isinstance(raw, str):
        raw = [raw]
    if not isinstance(raw, (list, tuple)):
        return []
    out: List[str] = []
    for v in raw:
        if isinstance(v, str) and v and v not in out:
            out.append(v)
    return out


def _marks(n: int) -> str:
    return ",".join("?" * n)


def _where(filters: Dict[str, Any]) -> Tuple[str, List[Any]]:
    sql: List[str] = []
    args: List[Any] = []
    f = filters or {}
    topics = filter_values(f, "topic")
    if topics:
        sql.append("n.id IN (SELECT note_id FROM note_topics WHERE topic IN (%s))" % _marks(len(topics)))
        args += topics
    kinds = filter_values(f, "kind")
    if kinds:
        sql.append("n.kind IN (%s)" % _marks(len(kinds)))
        args += kinds
    for flag, kind in (("vendor", "vendor"), ("model", "model"), ("tool", "tool"), ("tag", "tag")):
        values = filter_values(f, flag)
        if values:
            sql.append("n.id IN (SELECT note_id FROM note_facts WHERE kind=? AND key IN (%s))"
                       % _marks(len(values)))
            args += [kind] + [entities.entity_key(v) for v in values]
    baselines = filter_values(f, "baseline")
    if baselines:
        sql.append("n.baseline IN (%s)" % _marks(len(baselines)))
        args += baselines
    if f.get("since"):
        sql.append("n.ingested>=?")
        args.append(f["since"])
    return "".join(" AND " + s for s in sql), args


def _run(conn, query: str, filters, limit: int) -> List[Tuple[int, str, str, str, str, float]]:
    where, args = _where(filters)
    sql = ("SELECT n.id, n.rel_path, n.title, n.ingested, n.kind, "
           "bm25(notes_fts, %s) AS s FROM notes_fts JOIN notes n ON n.id = notes_fts.rowid "
           "WHERE notes_fts MATCH ?%s ORDER BY s ASC, n.ingested DESC, n.rel_path ASC LIMIT ?"
           % (", ".join(repr(w) for w in WEIGHTS), where))
    return conn.execute(sql, [query] + args + [limit]).fetchall()


def search(conn: sqlite3.Connection, terms, filters, limit: int) -> List[Found]:
    words = _word_tokens(terms)
    if not words or limit <= 0:
        return []
    strict = " AND ".join('"%s"' % w for w in words)
    loose = " AND ".join('"%s"*' % loose_prefix(w) for w in words)
    out: List[Found] = []
    seen = set()
    for row in _run(conn, strict, filters, limit):
        seen.add(row[0])
        out.append(Found(row[1], row[2], row[3], row[4], round(-row[5], 3), False))
    if len(out) < limit:
        for row in _run(conn, loose, filters, limit + len(seen)):
            if row[0] in seen:
                continue
            seen.add(row[0])
            out.append(Found(row[1], row[2], row[3], row[4], round(-row[5], 3) - 1000, True))
    return out[:limit]


def _any_query(strict: List[str], loose: List[str]) -> str:
    return " OR ".join(['"%s"' % w for w in strict] + ['"%s"*' % w for w in loose])


def search_notes(conn: sqlite3.Connection, strict: List[str], loose: List[str],
                 limit: int) -> List[Tuple[int, float]]:
    """(note id, score) for notes matching ANY strict word or loose prefix; best first."""
    query = _any_query(strict, loose)
    if not query or limit <= 0:
        return []
    sql = ("SELECT n.id, bm25(notes_fts, %s) AS s FROM notes_fts JOIN notes n ON n.id = notes_fts.rowid "
           "WHERE notes_fts MATCH ? ORDER BY s ASC, n.ingested DESC, n.rel_path ASC LIMIT ?"
           % ", ".join(repr(w) for w in WEIGHTS))
    return [(r[0], -r[1]) for r in conn.execute(sql, (query, limit)).fetchall()]


def search_chunks(conn: sqlite3.Connection, strict: List[str], loose: List[str],
                  limit: int) -> List[Tuple[int, int, str, str, float]]:
    """(chunk id, note id, label, text, score) for passages matching ANY word; best first."""
    query = _any_query(strict, loose)
    if not query or limit <= 0:
        return []
    sql = ("SELECT c.id, c.note_id, c.label, c.text, bm25(chunks_fts) AS s FROM chunks_fts "
           "JOIN chunks c ON c.id = chunks_fts.rowid WHERE chunks_fts MATCH ? "
           "ORDER BY s ASC, c.id ASC LIMIT ?")
    return [(r[0], r[1], r[2], r[3], -r[4]) for r in conn.execute(sql, (query, limit)).fetchall()]


def topics_of(conn: sqlite3.Connection, rel_path: str) -> List[str]:
    rows = conn.execute("SELECT t.topic FROM note_topics t JOIN notes n ON n.id=t.note_id "
                        "WHERE n.rel_path=?", (rel_path,)).fetchall()
    order = {s: i for i, s in enumerate(topics_mod.active().slugs)}
    return sorted((r[0] for r in rows), key=lambda t: order.get(t, 99))


def note_extras(conn: sqlite3.Connection, rel_path: str) -> Tuple[str, str, str, int]:
    """(summary, source, channel, duration_seconds) of one note; empty when it is not indexed."""
    row = conn.execute("SELECT summary, source, channel, duration_seconds FROM notes "
                       "WHERE rel_path=?", (rel_path,)).fetchone()
    if not row:
        return "", "", "", 0
    return row[0] or "", row[1] or "", row[2] or "", int(row[3] or 0)


def all_metas(conn: sqlite3.Connection, with_baseline: bool = False) -> List[kb_index.NoteMeta]:
    """Every note as step 04's NoteMeta, read from the index."""
    facts: Dict[int, Dict[str, List[str]]] = {}
    for nid, kind, name in conn.execute("SELECT note_id, kind, name FROM note_facts ORDER BY rowid"):
        facts.setdefault(nid, {}).setdefault(kind, []).append(name)
    topics: Dict[int, List[str]] = {}
    for nid, topic in conn.execute("SELECT note_id, topic FROM note_topics ORDER BY rowid"):
        topics.setdefault(nid, []).append(topic)
    out = []
    rows = conn.execute("SELECT id, rel_path, title, source, kind, ingested, summary, baseline, "
                        "channel, duration_seconds FROM notes ORDER BY ingested DESC, rel_path ASC").fetchall()
    for nid, rel, title, source, kind, ingested, summary, baseline, channel, secs in rows:
        if kind == "baseline" and not with_baseline:
            continue
        f = facts.get(nid, {})
        out.append(kb_index.NoteMeta(
            title=title, source=source, kind=kind, ingested=ingested,
            topics=topics.get(nid, []), summary=summary, rel_path=rel, warnings=[],
            vendors=f.get("vendor", []), models=f.get("model", []), tools=f.get("tool", []),
            tags=f.get("tag", []), baseline=baseline,
            channel=channel or "", duration_seconds=int(secs or 0)))
    return out


# ---------------------------------------------------------------- text for the answer

def match_line_and_hits(path: Path, title: str, words: List[str], loose: bool) -> Tuple[int, str]:
    """(hit count, first matching body line) from the note's original text, fold-aware."""
    try:
        text = path.read_text(encoding="utf-8", errors="replace")
    except OSError:
        return 0, ""
    body = _body_text(text)
    wanted = [loose_prefix(w) if loose else w for w in words]
    hay = textfold.fold("%s\n%s" % (title, body))
    hits = 0
    for w in wanted:
        hits += hay.count(w)
    if hits == 0 and not loose:
        hits = sum(hay.count(loose_prefix(w)) for w in words)
        wanted = [loose_prefix(w) for w in words]
    line = ""
    for raw in body.split("\n"):
        folded = textfold.fold(raw)
        if any(w in folded for w in wanted):
            line = raw.strip()[:LINE_MAX]
            break
    return hits, line


def note_id(conn: sqlite3.Connection, rel_path: str) -> Optional[int]:
    row = conn.execute("SELECT id FROM notes WHERE rel_path=?", (rel_path,)).fetchone()
    return row[0] if row else None
