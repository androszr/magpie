"""The one command: ingest | doctor | settings | reindex | search | open | terminal."""
from __future__ import annotations

import argparse
import json
import os
import signal
import sys
import threading
import time

from magpie import doctor as doctor_mod
from magpie import ingest as ingest_mod
from magpie import settings as settings_mod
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
    sub = p.add_subparsers(dest="command", metavar="{ingest,doctor,settings,reindex,search,open,terminal}")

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

    sea = sub.add_parser("search", help="find notes by a few words")
    sea.add_argument("terms", nargs="*")
    sea.add_argument("--kb", default=None, help="knowledge-base folder")
    sea.add_argument("--json", action="store_true")
    sea.add_argument("--limit", type=int, default=20)

    opn = sub.add_parser("open", help="open the knowledge base folder in Finder")
    opn.add_argument("--kb", default=None, help="knowledge-base folder")

    ter = sub.add_parser("terminal", help="open Terminal on a Claude session that can read the knowledge base")
    ter.add_argument("--kb", default=None, help="knowledge-base folder")

    for sp in [ing, doc, st, get, setp, rei, sea, opn, ter]:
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
    return kb_index.run_reindex(_kb_arg(args), "command", args.json, stdout, stderr)


def _cmd_search(args, stdout, stderr) -> int:
    if not args.terms or not " ".join(args.terms).split():
        stderr.write("usage: magpie search <terms...> [--kb DIR] [--json] [--limit N]\n")
        return 2
    hits = search_mod.search(_kb_arg(args), args.terms, args.limit)
    track("kb_searched", {"terms_count": len(" ".join(args.terms).split()),
                          "results_count": len(hits), "json": bool(args.json)})
    if args.json:
        stdout.write(json.dumps({
            "terms": " ".join(args.terms).split(),
            "results": [{"title": h.title, "path": h.path, "hits": h.hits, "line": h.line}
                        for h in hits]}, ensure_ascii=False) + "\n")
    else:
        for h in hits:
            stdout.write("%s\n  %s\n  %s\n" % (h.title, h.path, h.line))
        if not hits:
            stderr.write("No notes match.\n")
    return 0 if hits else 1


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
        if args.command == "open":
            return _cmd_open(args, stdout, stderr)
        if args.command == "terminal":
            return _cmd_terminal(args, stdout, stderr)
        return _cmd_settings(args, stdout, stderr)
    except Exception:
        import traceback
        traceback.print_exc(file=stderr)
        return 1
