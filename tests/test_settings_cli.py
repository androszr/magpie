import io
import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from magpie import cli


def run(*argv):
    out, err = io.StringIO(), io.StringIO()
    code = cli.main(list(argv), out, err)
    return code, out.getvalue(), err.getvalue()


class SettingsCommandTests(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.mkdtemp()
        self.path = os.path.join(self.dir, "settings.json")
        p = mock.patch.dict(os.environ, {
            "MAGPIE_SETTINGS": self.path,
            "MAGPIE_ANALYTICS_LOG": os.path.join(self.dir, "events.jsonl")})
        p.start()
        self.addCleanup(p.stop)

    def get(self):
        code, out, _ = run("settings", "get", "--json")
        self.assertEqual(code, 0)
        return json.loads(out)

    def test_missing_file_gives_defaults(self):
        d = self.get()
        self.assertEqual((d["browser"], d["max_parallel"], d["open_when_done"]), ("chrome", 2, False))
        self.assertFalse(os.path.exists(self.path))

    def test_open_when_done_round_trips(self):
        self.assertEqual(run("settings", "set", "open_when_done", "true")[0], 0)
        self.assertIs(self.get()["open_when_done"], True)
        self.assertEqual(run("settings", "set", "open_when_done", "false")[0], 0)
        self.assertIs(self.get()["open_when_done"], False)

    def test_open_when_done_rejects_words(self):
        self.assertEqual(run("settings", "set", "open_when_done", "yes")[0], 2)

    def test_unknown_key_survives_a_set(self):
        Path(self.path).write_text(json.dumps({"future_key": [1, 2]}))
        self.assertEqual(run("settings", "set", "max_parallel", "3")[0], 0)
        saved = json.loads(Path(self.path).read_text())
        self.assertEqual(saved["future_key"], [1, 2])
        self.assertEqual(saved["max_parallel"], 3)

    def test_bad_browser_exits_2_and_leaves_the_file(self):
        Path(self.path).write_text(json.dumps({"browser": "safari"}))
        before = Path(self.path).read_text()
        code, _, err = run("settings", "set", "browser", "edge")
        self.assertEqual(code, 2)
        self.assertTrue(err.strip())
        self.assertEqual(Path(self.path).read_text(), before)

    def test_max_parallel_outside_one_to_four_exits_2(self):
        self.assertEqual(run("settings", "set", "max_parallel", "0")[0], 2)
        self.assertEqual(run("settings", "set", "max_parallel", "5")[0], 2)
        self.assertEqual(run("settings", "set", "max_parallel", "4")[0], 0)

    def test_kb_dir_must_be_absolute(self):
        self.assertEqual(run("settings", "set", "kb_dir", "relative/folder")[0], 2)
        self.assertEqual(run("settings", "set", "kb_dir", "/tmp/somewhere")[0], 0)
        self.assertEqual(self.get()["kb_dir"], "/tmp/somewhere")

    def test_corrupt_file_reads_as_defaults(self):
        Path(self.path).write_text("{not json")
        code, out, _ = run("settings", "get", "--json")
        self.assertEqual(code, 0)
        self.assertEqual(json.loads(out)["max_parallel"], 2)
        self.assertEqual(Path(self.path).read_text(), "{not json")

    def test_a_set_on_a_corrupt_file_keeps_the_original_aside(self):
        Path(self.path).write_text("{not json")
        self.assertEqual(run("settings", "set", "browser", "safari")[0], 0)
        backups = [n for n in os.listdir(self.dir) if n.startswith("settings.json.bak")]
        self.assertEqual(len(backups), 1)
        self.assertEqual((Path(self.dir) / backups[0]).read_text(), "{not json")


if __name__ == "__main__":
    unittest.main()
