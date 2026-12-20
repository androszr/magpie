import io
import json
import os
import stat
import tempfile
import unittest
from datetime import datetime, timezone
from pathlib import Path
from unittest import mock

from magpie import cli, inbox


def run(*argv):
    out, err = io.StringIO(), io.StringIO()
    code = cli.main(list(argv), out, err)
    return code, out.getvalue(), err.getvalue()


class InboxBase(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.dir = Path(self.tmp.name)
        self.inbox = self.dir / "inbox"
        self.events = self.dir / "events.jsonl"
        p = mock.patch.dict(os.environ, {
            "MAGPIE_SETTINGS": str(self.dir / "settings.json"),
            "MAGPIE_INBOX": str(self.inbox),
            "MAGPIE_ANALYTICS_LOG": str(self.events)})
        p.start()
        self.addCleanup(p.stop)
        os.environ.pop("MAGPIE_ANALYTICS", None)

    def files(self):
        return sorted(p.name for p in self.inbox.iterdir()) if self.inbox.exists() else []

    def tracked(self):
        if not self.events.exists():
            return []
        return [json.loads(l) for l in self.events.read_text().splitlines()]


class FolderTests(InboxBase):
    def test_env_override(self):
        self.assertEqual(inbox.inbox_dir(), self.inbox)

    def test_default_is_beside_settings(self):
        with mock.patch.dict(os.environ, {"MAGPIE_SETTINGS": str(self.dir / "s" / "settings.json")}):
            os.environ.pop("MAGPIE_INBOX", None)
            self.assertEqual(inbox.inbox_dir(), self.dir / "s" / "inbox")


class WriteTests(InboxBase):
    def test_writes_one_private_file_atomically(self):
        when = datetime(2026, 12, 19, 10, 15, 30, 123456, tzinfo=timezone.utc)
        stem = inbox.write_link("  https://example.com/a?b=1  ", now=when)
        self.assertEqual(self.files(), [stem + ".json"])
        self.assertTrue(stem.startswith("20261219T101530123456Z-"))
        path = self.inbox / (stem + ".json")
        self.assertEqual(stat.S_IMODE(path.stat().st_mode), 0o600)
        self.assertEqual(stat.S_IMODE(self.inbox.stat().st_mode), 0o700)
        data = json.loads(path.read_text())
        self.assertEqual(data, {"schema": 1, "input": "https://example.com/a?b=1",
                                "source": "dark-army", "created_at": "2026-12-19T10:15:30Z"})
        self.assertFalse(any(n.startswith(".tmp-") for n in self.files()))

    def test_two_writes_two_files(self):
        a = inbox.write_link("https://example.com/a")
        b = inbox.write_link("https://example.com/a")
        self.assertNotEqual(a, b)
        self.assertEqual(len(self.files()), 2)

    def test_refusals(self):
        bad = ["file:///etc/passwd", "javascript:alert(1)", "https://exa mple.com/",
               "https://example.com/a b", "https://example.com/\x00", "https://example.com/\u200b",
               "https://user:pw@example.com/", "https://user@example.com/", "https:///nohost",
               "ftp://example.com/", "", "   ", "example.com", "https://example.com:99999/",
               "https://example.com/" + "a" * 2048]
        for link in bad:
            with self.assertRaises(inbox.InboxError, msg=repr(link)) as cm:
                inbox.write_link(link)
            self.assertEqual(cm.exception.reason, "bad_url")
        self.assertEqual(self.files(), [])

    def test_longest_allowed(self):
        link = "https://example.com/" + "a" * (2048 - len("https://example.com/"))
        inbox.write_link(link)
        self.assertEqual(len(self.files()), 1)

    def test_bad_source(self):
        with self.assertRaises(inbox.InboxError) as cm:
            inbox.write_link("https://example.com/", source="Dark Army")
        self.assertEqual(cm.exception.reason, "bad_source")

    def test_unwritable_folder_is_write_failed(self):
        blocker = self.dir / "file"
        blocker.write_text("x")
        with self.assertRaises(inbox.InboxError) as cm:
            inbox.write_link("https://example.com/", folder=blocker / "inbox")
        self.assertEqual(cm.exception.reason, "write_failed")


class EnqueueCommandTests(InboxBase):
    def test_json_ok(self):
        code, out, err = run("enqueue", "--json", "--", "https://example.com/a")
        self.assertEqual(code, 0, err)
        lines = out.splitlines()
        self.assertEqual(len(lines), 1)
        obj = json.loads(lines[0])
        self.assertEqual(set(obj), {"event", "status", "id", "error"})
        self.assertEqual((obj["event"], obj["status"], obj["error"]), ("enqueued", "ok", None))
        self.assertEqual(self.files(), [obj["id"] + ".json"])
        ev = [e for e in self.tracked() if e["event"] == "inbox_link_enqueued"]
        self.assertEqual(ev[-1]["outcome"], "ok")
        self.assertEqual(ev[-1]["source"], "dark-army")
        self.assertNotIn("example.com", self.events.read_text())

    def test_json_bad_url(self):
        code, out, err = run("enqueue", "--json", "--", "file:///etc/passwd")
        self.assertEqual(code, 1)
        self.assertEqual(json.loads(out), {"event": "enqueued", "status": "failed",
                                           "id": None, "error": "bad_url"})
        self.assertEqual(self.files(), [])

    def test_human_bad_url(self):
        code, out, err = run("enqueue", "--", "javascript:alert(1)")
        self.assertEqual(code, 1)
        self.assertIn("bad_url", err)
        self.assertEqual(out, "")

    def test_human_ok_prints_one_line(self):
        code, out, err = run("enqueue", "https://example.com/a")
        self.assertEqual(code, 0)
        self.assertEqual(len(out.splitlines()), 1)

    def test_double_dash_keeps_a_dash_link_from_being_an_option(self):
        code, out, _ = run("enqueue", "--json", "--", "--source=evil")
        self.assertEqual(code, 1)
        self.assertEqual(json.loads(out)["error"], "bad_url")
        self.assertEqual(self.files(), [])

    def test_source_flag(self):
        code, out, _ = run("enqueue", "--json", "--source", "share-sheet", "--", "https://example.com/")
        self.assertEqual(code, 0)
        data = json.loads((self.inbox / (json.loads(out)["id"] + ".json")).read_text())
        self.assertEqual(data["source"], "share-sheet")

    def test_bad_source_is_usage(self):
        code, out, err = run("enqueue", "--json", "--source", "Bad Source", "--", "https://example.com/")
        self.assertEqual(code, 2)
        self.assertEqual(self.files(), [])

    def test_missing_link_is_usage(self):
        code, _, _ = run("enqueue", "--json")
        self.assertEqual(code, 2)


if __name__ == "__main__":
    unittest.main()


class EnqueueBaseTests(InboxBase):
    """`magpie enqueue --base` names the knowledge base in the file; without it the file names none."""

    def setUp(self):
        super().setUp()
        (self.dir / "settings.json").write_text(json.dumps({"kb_dir": str(self.dir / "K")}))
        code, _, err = run("kb", "add", "--path=%s" % (self.dir / "Cooking"), "--json", "--", "Cooking")
        self.assertEqual(code, 0, err)

    def body(self, stem):
        return json.loads((self.inbox / (stem + ".json")).read_text())

    def test_base_by_name_writes_its_id(self):
        code, out, err = run("enqueue", "--json", "--base", "Cooking", "--", "https://example.com/a")
        self.assertEqual(code, 0, err)
        self.assertEqual(self.body(json.loads(out)["id"])["kb"], "cooking")
        ev = [e for e in self.tracked() if e["event"] == "inbox_link_enqueued"]
        self.assertIs(ev[-1]["base_named"], True)
        self.assertNotIn("Cooking", self.events.read_text())

    def test_no_base_writes_no_kb_key(self):
        code, out, err = run("enqueue", "--json", "--", "https://example.com/a")
        self.assertEqual(code, 0, err)
        self.assertNotIn("kb", self.body(json.loads(out)["id"]))

    def test_unknown_base_writes_nothing(self):
        code, out, err = run("enqueue", "--json", "--base", "nope", "--", "https://example.com/a")
        self.assertEqual(code, 1)
        self.assertEqual(json.loads(out), {"event": "enqueued", "status": "failed",
                                           "id": None, "error": "unknown_base"})
        self.assertEqual(self.files(), [])
