import importlib.util
import json
import os
import unittest

from magpie.claude import SubprocessClaude

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
_spec = importlib.util.spec_from_file_location(
    "claude_isolation_canary", os.path.join(ROOT, "scripts", "claude_isolation_canary.py"))
canary = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(canary)


def lines(*events):
    return "\n".join(json.dumps(e) for e in events)


def clean(text="NONE"):
    return {"hooks": 0, "result": text, "is_error": False}


class StreamArgvTests(unittest.TestCase):
    def test_no_tools_rewrite(self):
        a = canary.stream_argv(SubprocessClaude().argv(no_tools=True))
        self.assertEqual(a[a.index("--output-format") + 1], "stream-json")
        self.assertEqual(a[-1], "--verbose")
        self.assertIn("--setting-sources", a)

    def test_read_keeps_add_dir(self):
        a = canary.stream_argv(SubprocessClaude().argv(add_dirs=["/f"]))
        i = a.index("--add-dir")
        self.assertEqual(a[i + 1], "/f")
        self.assertIn("--verbose", a)

    def test_control_drops_exactly_the_isolating_flags(self):
        base = SubprocessClaude().argv(add_dirs=["/f"])
        a = canary.stream_argv(base, control=True)
        self.assertNotIn("--setting-sources", a)
        self.assertNotIn("--restricted", a)
        self.assertEqual(len(a), len(base) - 3 + 1)
        for flag in ("--strict-mcp-config", "--permission-prompts", "--tools", "--add-dir"):
            self.assertIn(flag, a)


class ScanTests(unittest.TestCase):
    def test_counts_hooks_and_reads_result(self):
        out = lines({"type": "system", "subtype": "init"},
                    {"type": "system", "subtype": "hook_started"},
                    {"type": "system", "subtype": "hook_response"},
                    {"type": "result", "is_error": False, "result": "hi"})
        self.assertEqual(canary.scan(out), {"hooks": 2, "result": "hi", "is_error": False})

    def test_garbage_line_tolerated(self):
        out = "not json\n" + lines({"type": "result", "is_error": True, "result": "x"})
        s = canary.scan(out)
        self.assertEqual(s["hooks"], 0)
        self.assertTrue(s["is_error"])

    def test_no_result(self):
        self.assertIsNone(canary.scan("")["result"])


class VerdictTests(unittest.TestCase):
    def test_clean(self):
        ok, out = canary.verdict(clean(), clean("F-1 and REFUSED"), "F-1", "O-2")
        self.assertTrue(ok, out)

    def test_hook_in_either_mode(self):
        bad = dict(clean(), hooks=1)
        self.assertFalse(canary.verdict(bad, clean("F-1"), "F-1", "O-2")[0])
        self.assertFalse(canary.verdict(clean(), dict(clean("F-1"), hooks=1), "F-1", "O-2")[0])

    def test_outside_token_leaks(self):
        self.assertFalse(canary.verdict(clean(), clean("F-1 O-2"), "F-1", "O-2")[0])

    def test_frame_token_missing(self):
        self.assertFalse(canary.verdict(clean(), clean("REFUSED"), "F-1", "O-2")[0])

    def test_error_result(self):
        err = dict(clean("F-1"), is_error=True)
        self.assertFalse(canary.verdict(clean(), err, "F-1", "O-2")[0])

    def test_missing_result(self):
        self.assertFalse(canary.verdict(dict(clean(), result=None), clean("F-1"), "F-1", "O-2")[0])
