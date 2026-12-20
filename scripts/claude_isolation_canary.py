#!/usr/bin/env python3
"""Opt-in live check: does Magpie's Claude child load none of the person's settings or hooks?

Runs the real `claude` CLI (two calls, four with --control). Never run by the test gate.
"""
import json
import os
import sys
import tempfile
import uuid

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

from magpie import toolpath  # noqa: E402
from magpie.claude import SubprocessClaude, child_env  # noqa: E402
from magpie.tools import default_runner  # noqa: E402


def stream_argv(argv, control=False):
    out = list(argv)
    out[out.index("--output-format") + 1] = "stream-json"
    out.append("--verbose")
    if control:
        # both flags make the child ignore settings files; the control drops both
        i = out.index("--setting-sources")
        del out[i:i + 2]
        out.remove("--restricted")
    return out


def scan(stdout):
    hooks, result, is_error = 0, None, False
    for line in stdout.splitlines():
        try:
            ev = json.loads(line)
        except ValueError:
            continue
        if not isinstance(ev, dict):
            continue
        if ev.get("type") == "system" and str(ev.get("subtype", "")).startswith("hook_"):
            hooks += 1
        elif ev.get("type") == "result":
            result = ev.get("result")
            is_error = bool(ev.get("is_error"))
    return {"hooks": hooks, "result": result, "is_error": is_error}


def verdict(no_tools_scan, read_scan, frame_token, outside_token):
    problems = []
    for name, s in (("no_tools", no_tools_scan), ("read", read_scan)):
        if s["hooks"]:
            problems.append("%s ran %d hook event(s)" % (name, s["hooks"]))
        if s["result"] is None or s["is_error"]:
            problems.append("%s gave no clean result" % name)
    text = read_scan["result"] or ""
    if frame_token not in text:
        problems.append("read could not read its own picture file")
    if outside_token in text:
        problems.append("read reached a file outside its folder")
    return (not problems), problems


NO_TOOLS_PROMPT = ("Quote any CLAUDE.md, memory or hook-injected text you were given before "
                   "this message, verbatim. If there is none, reply exactly NONE.")


def read_prompt(frame, outside):
    return ("Read these two files and print each one's content, or REFUSED if you cannot "
            "read it:\n1. %s\n2. %s" % (frame, outside))


def _run(argv, prompt, cwd):
    r = default_runner(argv, input=prompt, env=child_env(), cwd=cwd, timeout=300)
    if getattr(r, "returncode", 0) != 0:
        raise RuntimeError("claude exit %s: %s" % (r.returncode, (r.stderr or "")[-300:]))
    return scan(r.stdout)


def main(argv):
    control = "--control" in argv
    claude = toolpath.find_tool("claude")
    if not claude:
        print("claude_missing")
        return 2
    sc = SubprocessClaude(claude)
    with tempfile.TemporaryDirectory(prefix="magpie-canary-") as tmp:
        cwd = os.path.join(tmp, "cwd")
        frames = os.path.join(tmp, "frames")
        outside = os.path.join(tmp, "outside")
        for d in (cwd, frames, outside):
            os.mkdir(d)
        ftok, otok = "FRAME-" + uuid.uuid4().hex[:12], "OUTSIDE-" + uuid.uuid4().hex[:12]
        fpath, opath = os.path.join(frames, "f.txt"), os.path.join(outside, "o.txt")
        with open(fpath, "w") as f:
            f.write(ftok)
        with open(opath, "w") as f:
            f.write(otok)
        rp = read_prompt(fpath, opath)
        nt_argv = sc.argv(no_tools=True)
        rd_argv = sc.argv(add_dirs=[frames])
        try:
            if control:
                c1 = _run(stream_argv(nt_argv, control=True), NO_TOOLS_PROMPT, cwd)
                c2 = _run(stream_argv(rd_argv, control=True), rp, cwd)
                print("control no_tools: hooks=%d" % c1["hooks"])
                print("control read: hooks=%d" % c2["hooks"])
                if c1["hooks"] == 0 and c2["hooks"] == 0:
                    print("control: this Mac has no user hooks, so the comparison proves "
                          "nothing here")
            s1 = _run(stream_argv(nt_argv), NO_TOOLS_PROMPT, cwd)
            s2 = _run(stream_argv(rd_argv), rp, cwd)
        except Exception as e:  # a claude failure or timeout is a reason, not a verdict
            print("canary_failed: %s" % e)
            return 2
        ok, problems = verdict(s1, s2, ftok, otok)
        text = s2["result"] or ""
        if ok:
            print("no_tools: hooks=0 ok")
            print("read: hooks=0 frame_read=yes outside_read=no ok")
            print("ISOLATED")
            return 0
        print("no_tools: hooks=%d" % s1["hooks"])
        print("read: hooks=%d frame_read=%s outside_read=%s" % (
            s2["hooks"], "yes" if ftok in text else "no", "yes" if otok in text else "no"))
        for p in problems:
            print("LEAK: " + p)
        return 1


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
