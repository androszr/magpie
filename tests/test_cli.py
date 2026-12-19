import io
import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from magpie import cli, ingest
from magpie.progress import Result


def run(*argv):
    out, err = io.StringIO(), io.StringIO()
    code = cli.main(list(argv), out, err)
    return code, out.getvalue(), err.getvalue()


def json_lines(text):
    return [json.loads(l) for l in text.splitlines()]


class CliBase(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.mkdtemp()
        p = mock.patch.dict(os.environ, {
            "MAGPIE_SETTINGS": os.path.join(self.dir, "settings.json"),
            "MAGPIE_ANALYTICS_LOG": os.path.join(self.dir, "events.jsonl")})
        p.start()
        self.addCleanup(p.stop)
        saved = dict(ingest.INGESTERS)
        self.addCleanup(lambda: (ingest.INGESTERS.clear(), ingest.INGESTERS.update(saved)))
        ingest.INGESTERS.clear()


class IngestTests(CliBase):
    def test_article_not_implemented(self):
        code, out, err = run("ingest", "https://example.com/post", "--json")
        lines = json_lines(out)
        self.assertEqual(code, 1)
        self.assertEqual(lines[0]["event"], "progress")
        self.assertEqual(lines[0]["stage"], "queued")
        last = lines[-1]
        self.assertEqual((last["event"], last["status"], last["kind"], last["error"]),
                         ("result", "failed", "article", "not_implemented"))

    def test_youtube_kinds(self):
        for url in ("https://www.youtube.com/watch?v=abc", "https://youtu.be/abc"):
            _, out, _ = run("ingest", url, "--json")
            self.assertEqual(json_lines(out)[-1]["kind"], "video")

    def test_existing_mp4_is_video(self):
        f = Path(self.dir) / "clip.mp4"
        f.write_bytes(b"")
        _, out, _ = run("ingest", str(f), "--json")
        self.assertEqual(json_lines(out)[-1]["kind"], "video")

    def test_missing_path_not_found(self):
        _, out, _ = run("ingest", os.path.join(self.dir, "nope.mp4"), "--json")
        self.assertEqual(json_lines(out)[-1]["error"], "not_found")

    def test_unsupported(self):
        txt = Path(self.dir) / "a.txt"
        txt.write_text("x")
        for src in (str(txt), "hello", "file:///etc/hosts"):
            _, out, _ = run("ingest", src, "--json")
            self.assertEqual(json_lines(out)[-1]["error"], "unsupported_input", src)

    def test_other_schemes_are_bad_url(self):
        for src in ("ftp://example.com/a", "http://", "gopher://x/y"):
            _, out, _ = run("ingest", src, "--json")
            self.assertEqual(json_lines(out)[-1]["error"], "bad_url", src)

    def test_usage_errors_exit_2_with_empty_stdout(self):
        for argv in ([], ["ingest"], ["ingest", "x", "--role", "bogus"], ["bogus"]):
            code, out, err = run(*argv)
            self.assertEqual(code, 2, argv)
            self.assertEqual(out, "")
            self.assertIn("usage", err)

    def test_registered_ingester_ok(self):
        ingest.register("article", lambda *a: Result("ok", note_path="/kb/notes/n.md", kind="article"))
        code, out, _ = run("ingest", "https://example.com/p")
        self.assertEqual(code, 0)
        self.assertEqual(out, "/kb/notes/n.md\n")

    def test_raising_ingester_is_internal_traceback_on_stderr(self):
        def boom(*a):
            raise RuntimeError("kaboom")
        ingest.register("article", boom)
        code, out, err = run("ingest", "https://example.com/p", "--json")
        self.assertEqual(code, 1)
        self.assertEqual(json_lines(out)[-1]["error"], "internal")
        self.assertIn("kaboom", err)
        self.assertNotIn("kaboom", out)

    def test_malformed_ingester_result_still_ends_in_a_result_line(self):
        bad = [None, Result("failed", kind="article", error="weird"),
               Result("ok", kind="article", error="fetch_failed"),
               Result("maybe", kind="article")]
        for r in bad:
            with self.subTest(result=r):
                ingest.register("article", lambda *a, r=r: r)
                code, out, err = run("ingest", "https://example.com/p", "--json")
                self.assertEqual(code, 1)
                last = json_lines(out)[-1]
                self.assertEqual((last["event"], last["status"], last["error"]),
                                 ("result", "failed", "internal"))
                self.assertIn("ingester returned", err)

    def test_badly_typed_result_fields_still_end_in_a_result_line(self):
        bad = [Result("ok", note_path=123, kind="article"),
               Result("ok", note_path="x", title=["t"], kind="article"),
               Result("ok", note_path="x", kind="podcast"),
               Result("ok", note_path="x", kind="article", warnings=None),
               Result("ok", note_path="x", kind="article", warnings=[1])]
        for r in bad:
            with self.subTest(result=r):
                ingest.register("article", lambda *a, r=r: r)
                code, out, err = run("ingest", "https://example.com/p", "--json")
                self.assertEqual(code, 1)
                last = json_lines(out)[-1]
                self.assertEqual((last["event"], last["status"], last["error"]),
                                 ("result", "failed", "internal"))
                self.assertIn("ingester returned", err)

    def test_path_note_path_is_reported_as_text(self):
        ingest.register("article", lambda *a: Result(
            "ok", note_path=Path("/kb/notes/n.md"), kind="article"))
        code, out, _ = run("ingest", "https://example.com/p", "--json")
        self.assertEqual(code, 0)
        self.assertEqual(json_lines(out)[-1]["note_path"], "/kb/notes/n.md")
        code, out, _ = run("ingest", "https://example.com/p")
        self.assertEqual((code, out), (0, "/kb/notes/n.md\n"))

    def test_kb_flag_overrides_settings_and_role_passes_through(self):
        seen = {}

        def fake(source, kb_dir, role, emitter, settings):
            seen.update(kb=kb_dir, role=role)
            return Result("ok", note_path="x", kind="article")
        ingest.register("article", fake)
        run("settings", "set", "kb_dir", "/from/settings")
        run("ingest", "https://example.com/p", "--kb", "/from/flag", "--role", "baseline")
        self.assertEqual(seen, {"kb": "/from/flag", "role": "baseline"})
        run("ingest", "https://example.com/p")
        self.assertEqual(seen["kb"], "/from/settings")

    def test_settings_warnings_reach_the_result(self):
        Path(os.environ["MAGPIE_SETTINGS"]).write_text("{bad")
        _, out, _ = run("ingest", "https://example.com/p", "--json")
        self.assertTrue(json_lines(out)[-1]["warnings"])

    def test_events_logged_without_the_url(self):
        run("ingest", "https://example.com/secret-path", "--json")
        text = Path(os.environ["MAGPIE_ANALYTICS_LOG"]).read_text()
        events = [json.loads(l)["event"] for l in text.splitlines()]
        self.assertEqual(events, ["ingest_started", "ingest_finished"])
        self.assertNotIn("secret-path", text)


class SettingsCliTests(CliBase):
    def test_round_trip(self):
        code, out, _ = run("settings")
        d = json.loads(out)
        self.assertEqual(code, 0)
        self.assertEqual(d["browser"], "chrome")
        self.assertEqual(d["path"], os.environ["MAGPIE_SETTINGS"])
        self.assertEqual(run("settings", "set", "browser", "safari")[0], 0)
        code, out, _ = run("settings", "get", "browser")
        self.assertEqual(json.loads(out), "safari")

    def test_bad_set_exits_2(self):
        self.assertEqual(run("settings", "set", "browser", "opera")[0], 2)
        self.assertEqual(run("settings", "set", "nope", "1")[0], 2)
        self.assertEqual(run("settings", "get", "nope")[0], 2)

    def test_set_logs_event(self):
        run("settings", "set", "max_parallel", "3")
        text = Path(os.environ["MAGPIE_ANALYTICS_LOG"]).read_text()
        self.assertEqual(json.loads(text.splitlines()[0])["key"], "max_parallel")


class DoctorTests(CliBase):
    def test_doctor_json_is_one_object(self):
        code, out, _ = run("doctor", "--json")
        self.assertIn(code, (0, 1))
        self.assertEqual(len(out.splitlines()), 1)
        d = json.loads(out)
        self.assertIn("tools", d)
        self.assertEqual(len(d["tools"]), 11)


class ClassifyTests(unittest.TestCase):
    def test_hosts(self):
        for host in ("youtube.com", "m.youtube.com", "music.youtube.com"):
            self.assertEqual(ingest.classify_source("https://%s/watch?v=1" % host), ("video", None))
        self.assertEqual(ingest.classify_source("http://notyoutube.com/x"), ("article", None))
        self.assertEqual(ingest.classify_source("~/missing/file.mp4"), (None, "not_found"))


if __name__ == "__main__":
    unittest.main()
