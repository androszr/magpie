import io
import json
import os
import unittest

from magpie.progress import ERRORS, STAGES, Emitter, Result


class FlushStream(io.StringIO):
    flushes = 0

    def flush(self):
        self.flushes += 1
        super().flush()


class ProgressTests(unittest.TestCase):
    def test_stage_and_error_lists(self):
        self.assertEqual(STAGES[0], "queued")
        self.assertEqual(STAGES[-1], "done")
        self.assertIn("not_implemented", ERRORS)
        self.assertEqual(len(ERRORS), 27)

    def test_progress_line_shape(self):
        out = io.StringIO()
        Emitter(True, out, io.StringIO()).progress("fetching", "héllo")
        d = json.loads(out.getvalue())
        self.assertEqual(d, {"event": "progress", "stage": "fetching", "message": "héllo"})
        self.assertIn("héllo", out.getvalue())

    def test_title_line_shape(self):
        out, err = io.StringIO(), io.StringIO()
        e = Emitter(True, out, err)
        e.title("  Two\n words ")
        e.title("   ")
        self.assertEqual([json.loads(l) for l in out.getvalue().splitlines()],
                         [{"event": "title", "title": "Two words"}])
        out, err = io.StringIO(), io.StringIO()
        Emitter(False, out, err).title("Hi")
        self.assertEqual((out.getvalue(), err.getvalue()), ("", "[title] Hi\n"))

    def test_unknown_stage_raises(self):
        with self.assertRaises(ValueError):
            Emitter(True, io.StringIO(), io.StringIO()).progress("nope", "x")

    def test_result_has_exactly_seven_keys(self):
        d = Result("failed", error="not_implemented").to_dict()
        self.assertEqual(set(d), {"event", "status", "note_path", "title",
                                  "kind", "warnings", "error"})
        self.assertEqual(d["event"], "result")

    def test_invalid_results_raise(self):
        e = Emitter(True, io.StringIO(), io.StringIO())
        with self.assertRaises(ValueError):
            e.result(Result("ok", error="internal"))
        with self.assertRaises(ValueError):
            e.result(Result("failed"))
        with self.assertRaises(ValueError):
            e.result(Result("failed", error="weird"))
        with self.assertRaises(ValueError):
            e.result(Result("maybe"))

    def test_human_mode_streams(self):
        out, err = io.StringIO(), io.StringIO()
        e = Emitter(False, out, err)
        e.progress("queued", "go")
        e.result(Result("ok", note_path="/kb/notes/a.md"))
        self.assertEqual(out.getvalue(), "/kb/notes/a.md\n")
        self.assertEqual(err.getvalue(), "[queued] go\n")

    def test_human_failure_goes_to_err(self):
        out, err = io.StringIO(), io.StringIO()
        Emitter(False, out, err).result(Result("failed", error="not_found", warnings=["w1"]))
        self.assertEqual(out.getvalue(), "")
        self.assertIn("error: not_found", err.getvalue())
        self.assertIn("w1", err.getvalue())

    def test_json_mode_flushes_each_line(self):
        out = FlushStream()
        e = Emitter(True, out, io.StringIO())
        e.progress("queued", "a")
        e.result(Result("failed", error="internal"))
        self.assertEqual(out.flushes, 2)
        self.assertEqual(len(out.getvalue().splitlines()), 2)

    def test_menu_bar_app_has_plain_words_for_every_error_reason(self):
        root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
        with open(os.path.join(root, "app", "Sources", "MagpieCore", "Job.swift")) as fh:
            swift = fh.read()
        missing = [r for r in ERRORS if 'case "%s":' % r not in swift]
        self.assertEqual(missing, [], "Job.swift shows these as raw codes")


if __name__ == "__main__":
    unittest.main()
