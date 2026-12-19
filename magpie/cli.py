"""The one command: ingest | doctor | settings | reindex | search | archive | open | terminal."""
from __future__ import annotations

import argparse
import json
import os
import re
import signal
import sqlite3
import sys
import threading
import time

from magpie import doctor as doctor_mod
from magpie import ingest as ingest_mod
from magpie import settings as settings_mod
from magpie import kb_db
from magpie import kb_index
from magpie import search as search_mod
from magpie import terminal as terminal_mod
from magpie import toolpath
from magpie import tools as tools_mod
from magpie.analytics import track
from magpie.progress import Emitter, Result


OPEN_RUNNER = tools_mod.default_runner


class _Parser(argparse.ArgumentParser):
    def error(self, message):
        self.print_usage(self._stderr)
        self._stderr.write("%s: error: %s\n" % (self.prog, message))
        raise SystemExit(2)


def build_parser(stdout, stderr):
    p = _Parser(prog="magpie", description="Magpie: file a link into the knowledge base.")
    p._stderr = stderr
    sub = p.add_subparsers(dest="command", metavar="{ingest,doctor,settings,reindex,search,related,list,facets,ask,digest,archive,open,terminal}")

    ing = sub.add_parser("ingest", help="read a link or video file and file it")
    ing.add_argument("source")
    ing.add_argument("--kb", default=None, help="knowledge-base folder")
    ing.add_argument("--role", choices=["note", "baseline"], default="note")
    ing.add_argument("--force", action="store_true",
                     help="with --role baseline: replace an existing baseline (a dated copy is kept)")
    ing.add_argument("--json", action="store_true", help="JSON Lines on stdout")

    doc = sub.add_parser("doctor", help="check the tools Magpie needs")
    doc.add_argument("--json", action="store_true")

    st = sub.add_parser("settings", help="show or change settings")
    st_sub = st.add_subparsers(dest="action")
    get = st_sub.add_parser("get")
    get.add_argument("key", nargs="?")
    get.add_argument("--json", action="store_true", help="the whole settings object")
    setp = st_sub.add_parser("set")
    setp.add_argument("key")
    setp.add_argument("value")

    rei = sub.add_parser("reindex", help="rebuild the front page and topic pages")
    rei.add_argument("--kb", default=None, help="knowledge-base folder")
    rei.add_argument("--json", action="store_true")
    rei.add_argument("--full", action="store_true", help="also rebuild the search index from nothing")

    def add_filters(sp):
        sp.add_argument("--topic", default=None, help="topic slug")
        sp.add_argument("--kind", default=None, help="article | video | baseline")
        sp.add_argument("--vendor", default=None)
        sp.add_argument("--model", default=None)
        sp.add_argument("--tool", default=None)
        sp.add_argument("--tag", default=None)
        sp.add_argument("--baseline", default=None,
                        choices=["new", "confirms", "extends", "contradicts", "unrelated"])
        sp.add_argument("--since", default=None, help="YYYY-MM-DD")

    sea = sub.add_parser("search", help="find notes by a few words")
    sea.add_argument("terms", nargs="*")
    sea.add_argument("--kb", default=None, help="knowledge-base folder")
    sea.add_argument("--json", action="store_true")
    sea.add_argument("--limit", type=int, default=20)
    add_filters(sea)

    rel = sub.add_parser("related", help="notes related to one note")
    rel.add_argument("note", help="a note's path, or its file name under notes/")
    rel.add_argument("--kb", default=None, help="knowledge-base folder")
    rel.add_argument("--json", action="store_true")
    rel.add_argument("--limit", type=int, default=8)

    lst = sub.add_parser("list", help="list notes, newest first")
    lst.add_argument("--kb", default=None, help="knowledge-base folder")
    lst.add_argument("--json", action="store_true")
    lst.add_argument("--limit", type=int, default=50)
    lst.add_argument("--offset", type=int, default=0)
    add_filters(lst)

    fac = sub.add_parser("facets", help="counts for every filter")
    fac.add_argument("--kb", default=None, help="knowledge-base folder")
    fac.add_argument("--json", action="store_true")

    ask = sub.add_parser("ask", help="ask the knowledge base a question")
    ask.add_argument("question", nargs="*")
    ask.add_argument("--kb", default=None, help="knowledge-base folder")
    ask.add_argument("--save", action="store_true", help="keep the answer as a page in answers/")
    ask.add_argument("--json", action="store_true", help="one JSON object on stdout")

    dig = sub.add_parser("digest", help="sum up a topic, a period, what changed or where notes disagree")
    dig.add_argument("--topic", default=None, help="topic slug")
    dig.add_argument("--since", default=None, help="YYYY-MM-DD")
    dig.add_argument("--baseline", action="store_true", help="what changed against where we are today")
    dig.add_argument("--disagreements", action="store_true", help="where notes disagree")
    dig.add_argument("--kb", default=None, help="knowledge-base folder")
    dig.add_argument("--save", action="store_true", help="keep the digest as a page in answers/")
    dig.add_argument("--json", action="store_true", help="one JSON object on stdout")

    arc = sub.add_parser("archive", help="move a note and its files into the knowledge base's archive folder (never deletes)")
    arc.add_argument("note", help="a note's path, or its file name under notes/")
    arc.add_argument("--keep", default=None, help="the duplicate that stays (a path or file name)")
    arc.add_argument("--kb", default=None, help="knowledge-base folder")
    arc.add_argument("--json", action="store_true")

    opn = sub.add_parser("open", help="open the knowledge base folder in Finder")
    opn.add_argument("--kb", default=None, help="knowledge-base folder")

    ter = sub.add_parser("terminal", help="open Terminal on a Claude session that can read the knowledge base")
    ter.add_argument("--kb", default=None, help="knowledge-base folder")

    for sp in [ing, doc, st, get, setp, rei, sea, rel, lst, fac, arc, opn, ter]:
        sp._stderr = stderr
    return p


def build_fetch_parser(stderr):
    """The hidden debugging command's own parser, so the main parser never names it."""
    p = _Parser(prog="magpie fetch-video")
    p._stderr = stderr
    p.add_argument("url")
    p.add_argument("--out", required=True)
    p.add_argument("--json", action="store_true")
    return p


class Cancelled(BaseException):
    """SIGTERM arrived: a BaseException so no `except Exception` swallows it, and the
    `finally` blocks that remove work folders still run."""


def _install_cancel_handler():
    """Turn SIGTERM into Cancelled. (`python -m magpie ingest --json` already leads its
    own process group, see __main__, so the app stops every helper tool with one signal.)"""
    if threading.current_thread() is not threading.main_thread():
        return lambda: None

    def _raise(signum, frame):
        signal.signal(signal.SIGTERM, signal.SIG_IGN)  # one cancel is enough
        raise Cancelled()

    previous = signal.signal(signal.SIGTERM, _raise)

    def restore():
        signal.signal(signal.SIGTERM, previous)
    return restore


def _cmd_ingest(args, stdout, stderr) -> int:
    settings, warnings = settings_mod.load()
    kb_dir = args.kb if args.kb else str(settings_mod.kb_dir(settings))
    emitter = Emitter(args.json, stdout, stderr)
    started = time.time()
    kind, _ = ingest_mod.classify_source(args.source)
    track("ingest_started", {"kind": kind or "unknown", "role": args.role, "json": bool(args.json)})
    restore = _install_cancel_handler()
    try:
        if args.role == "baseline":
            result = ingest_mod.run_ingest(args.source, kb_dir, args.role, emitter, settings,
                                           force=bool(args.force))
        else:
            result = ingest_mod.run_ingest(args.source, kb_dir, args.role, emitter, settings)
    except Cancelled:
        result = Result("failed", kind=kind, error="cancelled")
    finally:
        restore()
    result.warnings = list(warnings) + list(result.warnings)
    emitter.result(result)
    track("ingest_finished", {
        "kind": result.kind or "unknown",
        "status": result.status,
        "error": result.error,
        "duration_ms": int((time.time() - started) * 1000),
        "warnings_count": len(result.warnings),
    })
    if result.error == "baseline_needs_video":
        return 2
    return 0 if result.status == "ok" else 1


def _cmd_doctor(args, stdout, stderr) -> int:
    settings, _ = settings_mod.load()
    checks = doctor_mod.run_checks(tools_mod.default_runner, toolpath.find_tool, settings)
    code = doctor_mod.exit_code(checks)
    track("doctor_ran", {
        "required_missing": sum(1 for c in checks if c.required and c.status == "missing"),
        "recommended_missing": sum(1 for c in checks if not c.required and c.status != "found"),
        "exit_code": code,
    })
    stdout.write(doctor_mod.render_json(checks) if args.json else doctor_mod.render_text(checks))
    return code


def _cmd_fetch_video(args, stdout, stderr) -> int:
    from magpie import youtube
    settings, warnings = settings_mod.load()
    try:
        result = youtube.download(args.url, args.out, settings=settings)
    except ValueError:
        stderr.write("error: not a single YouTube video link (not_a_video)\n")
        return 2
    result.warnings = list(warnings) + list(result.warnings)
    if args.json:
        stdout.write(json.dumps(result.to_dict(), ensure_ascii=False) + "\n")
    else:
        stderr.write("status: %s%s; sign-in read: %s\n" % (
            result.status, " (%s)" % result.reason if result.reason else "",
            "yes" if result.cookies_read else "no"))
        for w in result.warnings:
            stderr.write("warning: %s\n" % w)
        if result.hint:
            stderr.write("hint: %s\n" % result.hint)
        path = result.video_path or result.info_path
        if path:
            stdout.write(str(path) + "\n")
    return 1 if result.status == "failed" else 0


def _kb_arg(args) -> str:
    settings, _ = settings_mod.load()
    return args.kb if args.kb else str(settings_mod.kb_dir(settings))


def _cmd_reindex(args, stdout, stderr) -> int:
    return kb_index.run_reindex(_kb_arg(args), "command", args.json, stdout, stderr,
                                full=bool(args.full))


def _filters(args):
    """The filters from the command line, or None after a usage error is written."""
    f = {k: getattr(args, k) for k in search_mod.FILTER_KEYS if getattr(args, k, None)}
    if f.get("since"):
        try:
            time.strptime(f["since"], "%Y-%m-%d")
        except ValueError:
            return None
        if not re.match(r"^\d{4}-\d{2}-\d{2}$", f["since"]):
            return None
    return f


def _cmd_search(args, stdout, stderr) -> int:
    if not args.terms or not " ".join(args.terms).split():
        stderr.write("usage: magpie search <terms...> [--topic T] [--kind K] [--vendor V] [--model M] "
                     "[--tool X] [--tag G] [--baseline R] [--since DATE] [--limit N] [--kb DIR] [--json]\n")
        return 2
    filters = _filters(args)
    if filters is None:
        stderr.write("error: --since must look like 2026-01-31\n")
        return 2
    report = search_mod.find(_kb_arg(args), args.terms, filters, args.limit)
    hits = report.hits
    track("kb_searched", {"terms_count": len(" ".join(args.terms).split()),
                          "results_count": len(hits), "json": bool(args.json),
                          "backend": report.backend, "filters_count": len(filters),
                          "loose_only": bool(report.loose_only)})
    if args.json:
        stdout.write(json.dumps({
            "terms": " ".join(args.terms).split(),
            "backend": report.backend,
            "results": [{"title": h.title, "path": h.path, "hits": h.hits, "line": h.line,
                         "score": h.score, "ingested": h.ingested, "kind": h.kind,
                         "topics": h.topics} for h in hits]}, ensure_ascii=False) + "\n")
    else:
        for h in hits:
            stdout.write("%s\n  %s\n  %s\n" % (h.title, h.path, h.line))
        if not hits:
            stderr.write("No notes match.\n")
    return 0 if hits else 1


def _print_outcome(o, args, stdout, stderr) -> int:
    from magpie import ask as ask_mod
    if args.json:
        stdout.write(json.dumps(ask_mod.to_json_object(o), ensure_ascii=False) + "\n")
    elif o.ok:
        stdout.write(o.markdown)
        for w in o.warnings:
            stderr.write("warning: %s\n" % w)
        if o.saved_path:
            stderr.write("Saved: %s\n" % o.saved_path)
    else:
        stderr.write("%s\n" % o.message)
        for w in o.warnings:
            stderr.write("warning: %s\n" % w)
        if o.not_covered:
            stdout.write("**Not covered by the notes:**\n" + "".join("- %s\n" % x for x in o.not_covered))
        if o.uncited:
            stdout.write("**Not backed by a note:**\n" + "".join("- %s\n" % x for x in o.uncited))
    return 0 if o.ok else 1


def _cmd_ask(args, stdout, stderr) -> int:
    from magpie import ask as ask_mod
    question = " ".join(args.question or []).strip()
    if not question:
        stderr.write("usage: magpie ask <question...> [--kb DIR] [--save] [--json]\n")
        return 2
    o = ask_mod.ask(_kb_arg(args), question, save=args.save, as_json=args.json)
    return _print_outcome(o, args, stdout, stderr)


def _cmd_digest(args, stdout, stderr) -> int:
    from magpie import ask as ask_mod
    if not (args.topic or args.since or args.baseline or args.disagreements):
        stderr.write("usage: magpie digest [--topic SLUG] [--since YYYY-MM-DD] "
                     "[--baseline | --disagreements] [--kb DIR] [--save] [--json]\n")
        return 2
    if args.baseline and args.disagreements:
        stderr.write("error: --baseline and --disagreements cannot be used together\n")
        return 2
    if args.since and _filters(args) is None:
        stderr.write("error: --since must look like 2026-01-31\n")
        return 2
    o = ask_mod.digest(_kb_arg(args), topic=args.topic, since=args.since, baseline=args.baseline,
                       disagreements=args.disagreements, save=args.save, as_json=args.json)
    return _print_outcome(o, args, stdout, stderr)


def _cmd_related(args, stdout, stderr) -> int:
    from pathlib import Path
    from magpie import related as related_mod
    kb = Path(_kb_arg(args))
    given = Path(args.note).expanduser()
    if given.is_file():
        note = given.resolve()
    else:
        note = (kb / "notes" / Path(args.note).name).resolve()
        if not note.is_file() and not note.name.endswith(".md"):
            note = (kb / "notes" / (Path(args.note).name + ".md")).resolve()
    try:
        rel = "notes/%s" % note.relative_to((kb / "notes").resolve()).as_posix()
    except ValueError:
        rel = ""
    if not rel or not note.is_file():
        stderr.write("error: no such note: %s\n" % args.note)
        return 2
    results = None
    try:
        conn = kb_db.open_index(kb)
        try:
            kb_db.refresh(kb, conn)
            results = related_mod.related(conn, rel, args.limit)
        finally:
            conn.close()
    except (kb_db.IndexUnavailable, sqlite3.Error):
        results = None
    if results is None:
        if args.json:
            stdout.write(json.dumps({"error": "index_unavailable"}) + "\n")
        stderr.write("error: the search index is not available, so related notes cannot be listed\n")
        return 1
    track("kb_related_shown", {"results_count": len(results),
                               "duplicates_count": sum(1 for r in results if r.duplicate)})
    rows = [{"title": r.title, "path": str((kb / r.path).resolve()), "score": r.score,
             "shared": r.shared, "duplicate": r.duplicate} for r in results]
    if args.json:
        stdout.write(json.dumps({"note": str(note), "results": rows}, ensure_ascii=False) + "\n")
    else:
        for r in rows:
            stdout.write("%s%s\n  %s\n  %s\n" % (r["title"], "  (possible duplicate)" if r["duplicate"] else "",
                                                 r["path"], ", ".join(r["shared"])))
        if not rows:
            stderr.write("No related notes.\n")
    return 0 if rows else 1


def _note_arg(kb, value):
    """A note's path, or its file name under notes/, as an absolute path (it may not exist)."""
    from pathlib import Path
    given = Path(value).expanduser()
    if given.is_file():
        return given.resolve()
    note = (kb / "notes" / Path(value).name)
    if not note.is_file() and not note.name.endswith(".md"):
        note = kb / "notes" / (Path(value).name + ".md")
    return note.resolve()


def _cmd_archive(args, stdout, stderr) -> int:
    from pathlib import Path
    from magpie import archive as archive_mod
    kb = Path(_kb_arg(args))
    note = _note_arg(kb, args.note)
    keep = _note_arg(kb, args.keep) if args.keep else None
    res = archive_mod.archive_note(kb, note, keep)
    reindexed = False
    warnings = list(res.warnings)
    if res.status == "archived":
        try:
            kb_index.rebuild_tracked(kb, "archive")
            reindexed = True
        except (kb_index.KbLockTimeout, OSError, ValueError):
            warnings.append("reindex_failed")
    track("kb_note_archived", {
        "outcome": res.status, "reason": res.reason, "items_count": len(res.moved),
        "had_frames": any(n.endswith("-frames") for n in res.moved), "reindexed": reindexed})
    if res.status == "archived":
        if args.json:
            stdout.write(json.dumps({"archived": str(res.folder.resolve()), "note": str(note),
                                     "kept": str(keep) if keep else None, "moved": res.moved,
                                     "reindexed": reindexed, "warnings": warnings}, ensure_ascii=False) + "\n")
        else:
            stdout.write("Archived %d items to %s\n" % (len(res.moved), res.folder))
        for w in warnings:
            stderr.write("warning: %s\n" % w)
        return 0
    if args.json:
        stdout.write(json.dumps({"error": res.reason, "folder": str(res.folder.resolve()) if res.folder else None,
                                 "moved": res.moved, "left": res.left}, ensure_ascii=False) + "\n")
    stderr.write("error: %s\n" % res.reason)
    return 2 if res.status == "refused" else 1


def _meta_row(kb, m):
    return {"title": m.title, "path": str((kb / m.rel_path).resolve()), "ingested": m.ingested,
            "kind": m.kind, "summary": m.summary, "topics": m.topics, "vendors": m.vendors,
            "models": m.models, "tools": m.tools, "tags": m.tags, "baseline": m.baseline}


def _cmd_list(args, stdout, stderr) -> int:
    from pathlib import Path
    filters = _filters(args)
    if filters is None:
        stderr.write("error: --since must look like 2026-01-31\n")
        return 2
    kb = Path(_kb_arg(args))
    backend, metas = search_mod.library(kb)
    metas = [m for m in metas if m.kind != "baseline" and search_mod.matches(m, filters)]
    page = metas[max(args.offset, 0):max(args.offset, 0) + max(args.limit, 0)]
    track("kb_browsed", {"view": "list", "filters_count": len(filters), "backend": backend})
    if args.json:
        stdout.write(json.dumps({"backend": backend, "total": len(metas),
                                 "results": [_meta_row(kb, m) for m in page]},
                                ensure_ascii=False) + "\n")
    else:
        for m in page:
            stdout.write("%s  %s  %s\n" % (m.ingested, m.title, m.summary))
    return 0


def _count_names(values):
    from collections import Counter
    counts = Counter()
    names = {}
    from magpie import entities
    for group in values:
        seen = set()
        for name in group:
            key = entities.entity_key(name)
            if not key or key in seen:
                continue
            seen.add(key)
            counts[key] += 1
            names.setdefault(key, {})
            names[key][name] = names[key].get(name, 0) + 1
    rows = [{"name": sorted(names[k].items(), key=lambda kv: (-kv[1], kv[0]))[0][0], "count": c}
            for k, c in counts.items()]
    return sorted(rows, key=lambda r: (-r["count"], r["name"].casefold()))


def _count_values(values, label="value"):
    from collections import Counter
    c = Counter(v for v in values if v)
    return [{label: k, "count": n} for k, n in sorted(c.items(), key=lambda kv: (-kv[1], kv[0]))]


def facets_of(metas):
    from magpie.topics import TOPICS
    topics = [{"slug": t.slug, "name": t.name, "count": sum(1 for m in metas if t.slug in m.topics)}
              for t in TOPICS]
    topics.sort(key=lambda r: (-r["count"], r["name"]))
    return {"notes": len(metas), "topics": topics,
            "kinds": _count_values([m.kind for m in metas]),
            "vendors": _count_names([m.vendors for m in metas]),
            "models": _count_names([m.models for m in metas]),
            "tools": _count_names([m.tools for m in metas]),
            "tags": _count_names([m.tags for m in metas]),
            "baseline": _count_values([m.baseline for m in metas]),
            "months": _count_values([m.ingested[:7] for m in metas if len(m.ingested) >= 7],
                                    "month")}


def _cmd_facets(args, stdout, stderr) -> int:
    backend, metas = search_mod.library(_kb_arg(args))
    metas = [m for m in metas if m.kind != "baseline"]
    out = facets_of(metas)
    track("kb_browsed", {"view": "facets", "filters_count": 0, "backend": backend})
    if args.json:
        d = {"backend": backend}
        d.update(out)
        stdout.write(json.dumps(d, ensure_ascii=False) + "\n")
    else:
        stdout.write("%d notes\n" % out["notes"])
        for key in ("topics", "kinds", "vendors", "models", "tools", "tags", "baseline", "months"):
            for r in out[key]:
                label = r.get("name") or r.get("value") or r.get("month")
                stdout.write("%s: %s (%d)\n" % (key, label, r["count"]))
    return 0


def _cmd_open(args, stdout, stderr) -> int:
    kb_dir = _kb_arg(args)
    from pathlib import Path
    Path(kb_dir).mkdir(parents=True, exist_ok=True)
    if not (Path(kb_dir) / "index.md").is_file():
        kb_index.run_reindex(kb_dir, "open", False, None, stderr)
    try:
        r = OPEN_RUNNER(["open", kb_dir])
    except Exception as e:
        stderr.write("error: could not open the folder (%s)\n" % type(e).__name__)
        return 1
    if r.returncode != 0:
        stderr.write("error: Finder could not open %s\n" % kb_dir)
        return 1
    track("kb_opened", {})
    return 0


def _cmd_terminal(args, stdout, stderr) -> int:
    from pathlib import Path
    kb_dir = _kb_arg(args)
    claude = toolpath.find_tool("claude")
    if not claude:
        track("kb_terminal_opened", {"outcome": "claude_missing"})
        stderr.write("error: the claude command was not found; install Claude Code first\n")
        return 1
    Path(kb_dir).mkdir(parents=True, exist_ok=True)
    if not (Path(kb_dir) / "index.md").is_file():
        kb_index.run_reindex(kb_dir, "open", False, None, stderr)
    script = terminal_mod.prepare(kb_dir, claude)
    try:
        r = OPEN_RUNNER(["open", "-a", "Terminal", str(script)])
    except Exception as e:
        track("kb_terminal_opened", {"outcome": "open_failed"})
        stderr.write("error: could not open Terminal (%s)\n" % type(e).__name__)
        return 1
    if r.returncode != 0:
        track("kb_terminal_opened", {"outcome": "open_failed"})
        stderr.write("error: Terminal could not be opened\n")
        return 1
    track("kb_terminal_opened", {"outcome": "opened"})
    return 0


def _cmd_settings(args, stdout, stderr) -> int:
    settings, warnings = settings_mod.load()
    for w in warnings:
        stderr.write("warning: %s\n" % w)
    if args.action is None:
        out = dict(settings)
        out["path"] = str(settings_mod.settings_path())
        stdout.write(json.dumps(out, ensure_ascii=False, sort_keys=True) + "\n")
        return 0
    if args.action == "get" and (args.json or args.key is None):
        out = dict(settings)
        out["path"] = str(settings_mod.settings_path())
        stdout.write(json.dumps(out, ensure_ascii=False, sort_keys=True) + "\n")
        return 0
    if args.action == "get":
        if args.key not in settings:
            stderr.write("error: unknown setting: %s\n" % args.key)
            return 2
        stdout.write(json.dumps(settings[args.key], ensure_ascii=False) + "\n")
        return 0
    try:
        value = settings_mod.set_value(args.key, args.value)
    except ValueError as e:
        stderr.write("error: %s\n" % e)
        return 2
    stdout.write(json.dumps(value, ensure_ascii=False) + "\n")
    return 0


def main(argv=None, stdout=None, stderr=None) -> int:
    stdout = stdout if stdout is not None else sys.stdout
    stderr = stderr if stderr is not None else sys.stderr
    parser = build_parser(stdout, stderr)
    raw = list(sys.argv[1:] if argv is None else argv)
    hidden = bool(raw) and raw[0] == "fetch-video"
    try:
        if hidden:
            args = build_fetch_parser(stderr).parse_args(raw[1:])
            args.command = "fetch-video"
        else:
            args = parser.parse_args(raw)
    except SystemExit as e:
        return e.code if isinstance(e.code, int) else 2
    if args.command is None:
        parser.print_usage(stderr)
        return 2
    try:
        if args.command == "ingest":
            return _cmd_ingest(args, stdout, stderr)
        if args.command == "doctor":
            return _cmd_doctor(args, stdout, stderr)
        if args.command == "fetch-video":
            return _cmd_fetch_video(args, stdout, stderr)
        if args.command == "reindex":
            return _cmd_reindex(args, stdout, stderr)
        if args.command == "search":
            return _cmd_search(args, stdout, stderr)
        if args.command == "related":
            return _cmd_related(args, stdout, stderr)
        if args.command == "list":
            return _cmd_list(args, stdout, stderr)
        if args.command == "facets":
            return _cmd_facets(args, stdout, stderr)
        if args.command == "ask":
            return _cmd_ask(args, stdout, stderr)
        if args.command == "digest":
            return _cmd_digest(args, stdout, stderr)
        if args.command == "archive":
            return _cmd_archive(args, stdout, stderr)
        if args.command == "open":
            return _cmd_open(args, stdout, stderr)
        if args.command == "terminal":
            return _cmd_terminal(args, stdout, stderr)
        return _cmd_settings(args, stdout, stderr)
    except Exception:
        import traceback
        traceback.print_exc(file=stderr)
        return 1
