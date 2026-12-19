import io
import json
import unittest
from unittest import mock

from magpie import cli
from tests.fakes import FakeClaude
from tests.kbhelp import IndexCase

KEYS = {"event", "status", "mode", "answer_markdown", "paragraphs", "sources", "not_covered",
        "uncited", "saved_path", "warnings", "error"}


def run(*argv):
    out, err = io.StringIO(), io.StringIO()
    code = cli.main(list(argv), out, err)
    return code, out.getvalue(), err.getvalue()


class CliAskTests(IndexCase):
    def setUp(self):
        super().setUp()
        self.note("Mistral runs customer service cheaply", vendors=["Mistral"], day="2026-06-02")
        self.note("Other piece on service", day="2026-06-03")

    def fake(self, *responses):
        f = FakeClaude(*responses)
        p = mock.patch("magpie.ask.SubprocessClaude", return_value=f)
        p.start()
        self.addCleanup(p.stop)
        return f

    def good(self):
        return json.dumps({"paragraphs": [{"text": "Mistral does it.", "sources": [1]}],
                           "not_covered": ["price"]})

    def test_json_success_has_exact_keys(self):
        self.fake(self.good())
        code, out, _ = run("ask", "--kb", self.kb, "--json", "customer", "service")
        self.assertEqual(code, 0)
        d = json.loads(out)
        self.assertEqual(set(d), KEYS)
        self.assertEqual(d["status"], "ok")
        self.assertEqual(d["mode"], "ask")
        self.assertIsNone(d["error"])
        self.assertEqual(d["sources"][0]["n"], 1)

    def test_json_each_failure_keeps_keys(self):
        code, out, _ = run("ask", "--kb", self.kb, "--json", "zzqqxx")
        d = json.loads(out)
        self.assertEqual((code, set(d), d["error"], d["status"]), (1, KEYS, "nothing_retrieved", "failed"))
        for responses, reason in (([json.dumps({"paragraphs": [{"text": "x", "sources": [9]}]})], "nothing_cited"),
                                  (["bad", "bad"], "invalid_output")):
            self.fake(*responses)
            code, out, _ = run("ask", "--kb", self.kb, "--json", "customer service")
            d = json.loads(out)
            self.assertEqual((code, set(d), d["error"]), (1, KEYS, reason))
            mock.patch.stopall()

    def test_claude_failed(self):
        from magpie.claude import ClaudeError
        self.fake(ClaudeError("missing"))
        code, out, _ = run("ask", "--kb", self.kb, "--json", "customer service")
        self.assertEqual((code, json.loads(out)["error"]), (1, "claude_failed"))

    def test_no_question_is_usage(self):
        self.assertEqual(run("ask", "--kb", self.kb)[0], 2)

    def test_digest_needs_a_flag_and_modes_exclude(self):
        self.assertEqual(run("digest", "--kb", self.kb)[0], 2)
        self.assertEqual(run("digest", "--kb", self.kb, "--baseline", "--disagreements")[0], 2)
        self.assertEqual(run("digest", "--kb", self.kb, "--since", "yesterday")[0], 2)

    def test_human_mode_markdown_on_stdout_warnings_on_stderr(self):
        self.fake("garbage", self.good())
        code, out, err = run("ask", "--kb", self.kb, "customer", "service")
        self.assertEqual(code, 0)
        self.assertIn("## Sources", out)
        self.assertIn("Mistral does it. [1]", out)
        self.assertNotIn("warning", out)
        self.assertIn("warning: claude_retried", err)

    def test_digest_json(self):
        self.fake(self.good())
        code, out, _ = run("digest", "--kb", self.kb, "--topic", "automation", "--json")
        d = json.loads(out)
        self.assertEqual((code, d["mode"], set(d)), (0, "digest", KEYS))

    def test_save_prints_path_in_json(self):
        self.fake(self.good())
        code, out, _ = run("ask", "--kb", self.kb, "--json", "--save", "customer service")
        self.assertTrue(json.loads(out)["saved_path"].endswith(".md"))


if __name__ == "__main__":
    unittest.main()
