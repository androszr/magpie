import io
import json
import os
import subprocess
import tempfile
import unittest
from datetime import date
from pathlib import Path
from unittest import mock

from magpie import cli, ingest, kb, kb_index
from magpie.progress import Result
from tests.fakes import FakeRunner, completed


def run(*argv):
    out, err = io.StringIO(), io.StringIO()
    code = cli.main(list(argv), out, err)
    return code, out.getvalue(), err.getvalue()


class KbCliBase(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.dir = self.tmp.name
        self.kb = os.path.join(self.dir, "kb")
        p = mock.patch.dict(os.environ, {
            "MAGPIE_SETTINGS": os.path.join(self.dir, "settings.json"),
            "MAGPIE_ANALYTICS_LOG": os.path.join(self.dir, "events.jsonl")})
        p.start()
        self.addCleanup(p.stop)
        Path(os.environ["MAGPIE_SETTINGS"]).write_text(json.dumps({"kb_dir": self.kb}))

    def file(self, title="Open models", summary="They cost less."):
        return kb.write_note(self.kb, kb.Note(
            title=title, source="https://e.com", kind="article", ingested=date(2026, 6, 1),
            topics=["automation"], summary=summary, why_it_matters="W."))


class ReindexTests(KbCliBase):
    def test_reindex_json_shape(self):
        self.file()
        code, out, _ = run("reindex", "--json")
        d = json.loads(out)
        self.assertEqual(code, 0)
        self.assertEqual(d["notes"], 1)
        self.assertIn("index.md", d["changed"])
        self.assertEqual(d["warnings"], [])

    def test_reindex_human_line(self):
        code, out, _ = run("reindex", "--kb", self.kb)
        self.assertEqual(code, 0)
        self.assertTrue(out.startswith("Rebuilt index and 5 topic pages from 0 notes"))

    def test_undecodable_page_exits_0_with_warning_file_unchanged(self):
        run("reindex", "--kb", self.kb)
        page = Path(self.kb, "topics", "automation.md")
        page.write_bytes(b"\xff\xfe mine\n")
        code, out, err = run("reindex", "--kb", self.kb, "--json")
        self.assertEqual(code, 0)
        self.assertIn("unreadable:topics/automation.md", json.loads(out)["warnings"])
        self.assertEqual(page.read_bytes(), b"\xff\xfe mine\n")

    def test_reindex_lock_timeout_exits_1(self):
        with mock.patch.object(kb_index, "rebuild", side_effect=kb_index.KbLockTimeout("x")):
            code, out, _ = run("reindex", "--json", "--kb", self.kb)
        self.assertEqual(code, 1)
        self.assertEqual(json.loads(out), {"error": "lock_timeout"})


class SearchTests(KbCliBase):
    def test_json_hit_and_miss_exit_codes(self):
        self.file()
        code, out, _ = run("search", "cost", "--json")
        d = json.loads(out)
        self.assertEqual(code, 0)
        self.assertEqual(d["terms"], ["cost"])
        self.assertEqual(sorted(d["results"][0]), ["hits", "line", "path", "title"])
        code, out, _ = run("search", "zzqqxx", "--json")
        self.assertEqual((code, json.loads(out)["results"]), (1, []))

    def test_human_form_and_nothing_matched(self):
        self.file()
        code, out, _ = run("search", "cost")
        self.assertEqual(code, 0)
        self.assertEqual(out.splitlines()[0], "Open models")
        code, out, err = run("search", "zzqqxx")
        self.assertEqual((code, out, err), (1, "", "No notes match.\n"))

    def test_no_terms_exits_2(self):
        code, _, err = run("search")
        self.assertEqual(code, 2)
        self.assertIn("usage", err)


class OpenTests(KbCliBase):
    def test_open_calls_runner_and_creates_index_first(self):
        runner = FakeRunner(completed())
        with mock.patch.object(cli, "OPEN_RUNNER", runner):
            code, _, _ = run("open")
        self.assertEqual(code, 0)
        self.assertEqual(runner.calls[0]["argv"], ["open", self.kb])
        self.assertTrue(os.path.isfile(os.path.join(self.kb, "index.md")))

    def test_open_failure_exits_1(self):
        with mock.patch.object(cli, "OPEN_RUNNER", FakeRunner(completed(returncode=1))):
            code, _, err = run("open", "--kb", self.kb)
        self.assertEqual(code, 1)
        self.assertIn("error", err)


class FilingHookTests(KbCliBase):
    def setUp(self):
        super().setUp()
        saved = dict(ingest.INGESTERS)
        self.addCleanup(lambda: (ingest.INGESTERS.clear(), ingest.INGESTERS.update(saved)))

        def fake(source, kb_dir, role, emitter, settings):
            path = self.file()
            return Result("ok", note_path=str(path), title="Open models", kind="article")
        ingest.INGESTERS["article"] = fake

    def test_filed_note_lands_on_index_and_topic_page(self):
        code, out, _ = run("ingest", "https://example.com/p", "--json", "--kb", self.kb)
        self.assertEqual(code, 0)
        self.assertNotIn("index_not_updated", out)
        self.assertIn("Open models", Path(self.kb, "index.md").read_text())
        self.assertIn("They cost less.", Path(self.kb, "topics", "automation.md").read_text())

    def test_rebuild_happens_before_done_is_emitted(self):
        seen = []

        def fake(source, kb_dir, role, emitter, settings):
            path = self.file()
            real = kb_index.rebuild
            emitter.progress("filing", "x")
            emitter.progress("done", str(path))
            return Result("ok", note_path=str(path), title="Open models", kind="article")
        ingest.INGESTERS["article"] = fake
        real = kb_index.rebuild

        def spy(kb_dir):
            seen.append("rebuild")
            return real(kb_dir)
        orig = cli.Emitter.progress

        def prog(self, stage, message=""):
            seen.append(stage)
            return orig(self, stage, message)
        with mock.patch.object(kb_index, "rebuild", spy), \
                mock.patch.object(cli.Emitter, "progress", prog):
            run("ingest", "https://example.com/p", "--json", "--kb", self.kb)
        self.assertLess(seen.index("rebuild"), seen.index("done"))
        self.assertEqual(seen.count("rebuild"), 1)

    def test_undecodable_value_error_is_a_warning(self):
        with mock.patch.object(kb_index, "rebuild", side_effect=ValueError("bytes")):
            code, out, _ = run("ingest", "https://example.com/p", "--json", "--kb", self.kb)
        last = json.loads(out.splitlines()[-1])
        self.assertEqual((code, last["status"]), (0, "ok"))
        self.assertIn("index_not_updated", last["warnings"])

    def test_rebuild_failure_is_a_warning_not_a_failure(self):
        with mock.patch.object(kb_index, "rebuild", side_effect=OSError("disk")):
            code, out, _ = run("ingest", "https://example.com/p", "--json", "--kb", self.kb)
        last = json.loads(out.splitlines()[-1])
        self.assertEqual(code, 0)
        self.assertEqual(last["status"], "ok")
        self.assertIn("index_not_updated", last["warnings"])

    def test_unexpected_rebuild_error_still_keeps_the_note_ok(self):
        with mock.patch.object(kb_index, "rebuild", side_effect=TypeError("bug")):
            code, out, _ = run("ingest", "https://example.com/p", "--json", "--kb", self.kb)
        last = json.loads(out.splitlines()[-1])
        self.assertEqual((code, last["status"]), (0, "ok"))
        self.assertIn("index_not_updated", last["warnings"])


if __name__ == "__main__":
    unittest.main()
