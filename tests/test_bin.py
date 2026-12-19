import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
BIN = str(ROOT / "bin" / "magpie")


class BinTests(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.mkdtemp()
        self.env = dict(os.environ)
        self.env["MAGPIE_SETTINGS"] = os.path.join(self.dir, "settings.json")
        self.env["MAGPIE_ANALYTICS_LOG"] = os.path.join(self.dir, "events.jsonl")
        self.env.pop("PYTHONPATH", None)

    def run_bin(self, *args):
        return subprocess.run([BIN] + list(args), capture_output=True, text=True,
                              env=self.env, cwd=self.dir)

    def test_ingest_of_a_link_without_a_video_id_ends_failed(self):
        r = self.run_bin("ingest", "https://youtu.be/abc", "--json",
                         "--kb", os.path.join(self.dir, "kb"))
        self.assertEqual(r.returncode, 1)
        lines = [json.loads(l) for l in r.stdout.splitlines()]
        self.assertEqual(lines[0]["stage"], "queued")
        self.assertEqual(lines[-1]["event"], "result")
        self.assertEqual(lines[-1]["error"], "not_a_youtube_video")
        self.assertFalse(os.path.exists(os.path.join(self.dir, "kb")))

    def test_no_args_exits_2_with_usage_on_stderr(self):
        r = self.run_bin()
        self.assertEqual(r.returncode, 2)
        self.assertEqual(r.stdout, "")
        self.assertIn("usage", r.stderr)

    def test_executable(self):
        self.assertTrue(os.access(BIN, os.X_OK))


if __name__ == "__main__":
    unittest.main()
