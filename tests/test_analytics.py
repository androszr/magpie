import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from magpie import analytics


class AnalyticsTests(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.mkdtemp()
        self.log = os.path.join(self.dir, "a", "events.jsonl")
        p = mock.patch.dict(os.environ, {"MAGPIE_ANALYTICS_LOG": self.log})
        p.start()
        self.addCleanup(p.stop)

    def lines(self):
        return [json.loads(l) for l in Path(self.log).read_text().splitlines()]

    def test_line_has_super_props_and_anon_id(self):
        analytics.track("ingest_started", {"kind": "article", "json": True, "n": 3})
        d = self.lines()[0]
        self.assertEqual(d["event"], "ingest_started")
        self.assertEqual(d["app"], "magpie")
        self.assertEqual(d["platform"], "macos")
        self.assertEqual(d["build"], "debug")
        self.assertIn("app_version", d)
        self.assertIn("ts", d)
        self.assertEqual(d["kind"], "article")
        self.assertEqual(d["n"], 3)
        self.assertTrue(d["anon_id"])

    def test_same_anon_id_across_calls(self):
        analytics.track("a_b")
        analytics.track("a_b")
        ids = {l["anon_id"] for l in self.lines()}
        self.assertEqual(len(ids), 1)

    def test_unsafe_props_dropped(self):
        analytics.track("a_b", {"long": "x" * 65, "ok": "x" * 64, "l": [1], "d": {"a": 1},
                                "none": None, "app": "evil"})
        d = self.lines()[0]
        self.assertNotIn("long", d)
        self.assertNotIn("l", d)
        self.assertNotIn("d", d)
        self.assertEqual(d["ok"], "x" * 64)
        self.assertIsNone(d["none"])
        self.assertEqual(d["app"], "magpie")

    def test_off_switch_writes_nothing(self):
        with mock.patch.dict(os.environ, {"MAGPIE_ANALYTICS": "off"}):
            analytics.track("a_b")
        self.assertFalse(os.path.exists(self.log))

    def test_unwritable_log_does_not_raise(self):
        blocker = os.path.join(self.dir, "file")
        Path(blocker).write_text("x")
        with mock.patch.dict(os.environ, {"MAGPIE_ANALYTICS_LOG": os.path.join(blocker, "x", "e.jsonl")}):
            analytics.track("a_b")


if __name__ == "__main__":
    unittest.main()
