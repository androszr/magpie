import json
import os
import subprocess
import unittest
from unittest import mock

from magpie.claude import ClaudeError, ISOLATION_FLAGS, SubprocessClaude, extract_json

from tests.fakes import FakeRunner, completed


def ok_stdout(text="hello"):
    return json.dumps({"type": "result", "is_error": False, "result": text})


class ClaudeTests(unittest.TestCase):
    def test_exact_argv_and_prompt_on_stdin(self):
        runner = FakeRunner(completed(ok_stdout("hi")))
        res = SubprocessClaude(runner=runner).run("the prompt")
        self.assertEqual(res.text, "hi")
        call = runner.calls[0]
        self.assertEqual(call["argv"], ["claude", "-p", "--output-format", "json",
                                        "--setting-sources", "", "--restricted",
                                        "--strict-mcp-config",
                                        "--permission-prompts", "none",
                                        "--tools", "Read"])
        self.assertEqual(call["input"], "the prompt")
        self.assertEqual(call["timeout"], 900)

    def test_no_tools_exact_argv(self):
        runner = FakeRunner(completed(ok_stdout()))
        SubprocessClaude(runner=runner).run("p", no_tools=True, cwd="/empty")
        self.assertEqual(runner.calls[0]["argv"], [
            "claude", "-p", "--output-format", "json", "--setting-sources", "",
            "--restricted", "--strict-mcp-config", "--permission-prompts", "none",
            "--tools", ""])

    def test_every_mode_loads_no_setting_sources(self):
        for no_tools, dirs in ((True, ()), (False, ()), (False, ["/frames"])):
            runner = FakeRunner(completed(ok_stdout()))
            SubprocessClaude(runner=runner).run("p", no_tools=no_tools, add_dirs=dirs,
                                                cwd="/empty")
            argv = runner.calls[0]["argv"]
            self.assertEqual(argv.count("--setting-sources"), 1)
            self.assertEqual(argv[argv.index("--setting-sources") + 1], "")
            self.assertEqual(argv[4:10], list(ISOLATION_FLAGS))
            for bad in ("--bare", "--settings", "--allowed-tools", "--allowedTools",
                        "--dangerously-skip-permissions", "--permission-mode"):
                self.assertNotIn(bad, argv)

    def test_no_tools_runs_in_the_given_folder(self):
        runner = FakeRunner(completed(ok_stdout()))
        SubprocessClaude(runner=runner).run("p", no_tools=True, cwd="/empty")
        self.assertEqual(runner.calls[0]["cwd"], "/empty")

    def test_restricted_in_both_forms(self):
        for argv in (SubprocessClaude().argv(), SubprocessClaude().argv(no_tools=True)):
            self.assertIn("--restricted", argv)
            for bad in ("--bare", "--allowed-tools", "--allowedTools",
                        "--dangerously-skip-permissions"):
                self.assertNotIn(bad, argv)

    def _recording_runner(self, seen, response):
        def runner(argv, *, input=None, timeout=None, env=None, cwd=None):
            seen["cwd"] = cwd
            seen["isdir"] = cwd is not None and os.path.isdir(cwd)
            seen["entries"] = os.listdir(cwd) if seen["isdir"] else None
            return response
        return runner

    def test_without_cwd_runs_in_a_fresh_empty_folder(self):
        seen = {}
        SubprocessClaude(runner=self._recording_runner(seen, completed(ok_stdout()))).run("p")
        self.assertIsNotNone(seen["cwd"])
        self.assertNotEqual(os.path.realpath(seen["cwd"]), os.path.realpath(os.getcwd()))
        self.assertTrue(seen["isdir"])
        self.assertEqual(seen["entries"], [])
        self.assertTrue(os.path.basename(seen["cwd"]).startswith("magpie-claude-"))
        self.assertFalse(os.path.exists(seen["cwd"]))

    def test_self_made_folder_removed_when_claude_fails(self):
        seen = {}
        runner = self._recording_runner(seen, completed("", 1))
        with self.assertRaises(ClaudeError) as cm:
            SubprocessClaude(runner=runner).run("p")
        self.assertEqual(cm.exception.reason, "exit_nonzero")
        self.assertTrue(seen["isdir"])
        self.assertFalse(os.path.exists(seen["cwd"]))

    def test_read_mode_has_no_bare_read_allow_rule_and_no_user_mcp(self):
        runner = FakeRunner(completed(ok_stdout()))
        SubprocessClaude(runner=runner).run("p", add_dirs=["/frames"])
        argv = runner.calls[0]["argv"]
        self.assertNotIn("--allowed-tools", argv)
        self.assertNotIn("--allowedTools", argv)
        self.assertEqual(argv[argv.index("--tools") + 1], "Read")
        self.assertIn("--strict-mcp-config", argv)
        self.assertEqual(argv[-2:], ["--add-dir", "/frames"])

    def test_add_dir_per_dir(self):
        runner = FakeRunner(completed(ok_stdout()))
        SubprocessClaude(runner=runner).run("p", add_dirs=["/a", "/b"])
        argv = runner.calls[0]["argv"]
        self.assertEqual(argv[-4:], ["--add-dir", "/a", "--add-dir", "/b"])

    def test_api_key_never_reaches_the_child(self):
        env = {"ANTHROPIC_API_KEY": "k", "ANTHROPIC_AUTH_TOKEN": "t", "ANTHROPIC_BASE_URL": "http://x",
               "CLAUDE_CODE_USE_BEDROCK": "1", "CLAUDE_CODE_USE_VERTEX": "1",
               "KEEP": "yes"}
        runner = FakeRunner(completed(ok_stdout()))
        with mock.patch.dict(os.environ, env):
            SubprocessClaude(runner=runner).run("p")
        child = runner.calls[0]["env"]
        for k in ("ANTHROPIC_API_KEY", "ANTHROPIC_AUTH_TOKEN", "ANTHROPIC_BASE_URL",
                  "CLAUDE_CODE_USE_BEDROCK", "CLAUDE_CODE_USE_VERTEX"):
            self.assertNotIn(k, child)
        self.assertEqual(child["KEEP"], "yes")

    def reason(self, response):
        with self.assertRaises(ClaudeError) as cm:
            SubprocessClaude(runner=FakeRunner(response)).run("p")
        return cm.exception.reason

    def test_reasons(self):
        self.assertEqual(self.reason(FileNotFoundError()), "missing")
        self.assertEqual(self.reason(subprocess.TimeoutExpired("claude", 1)), "timeout")
        self.assertEqual(self.reason(completed("", 1)), "exit_nonzero")
        self.assertEqual(self.reason(completed("not json")), "bad_output")
        self.assertEqual(self.reason(completed("[1]")), "bad_output")
        self.assertEqual(self.reason(completed(json.dumps({"is_error": False}))), "bad_output")
        self.assertEqual(self.reason(completed(json.dumps({"is_error": True, "result": "x"}))),
                         "is_error")

    def test_usage_limit_is_its_own_reason(self):
        limit = "You've hit your 5-hour limit \u00b7 resets 6:10pm (Europe/Warsaw)"
        self.assertEqual(self.reason(completed(json.dumps({"type": "result", "is_error": True, "result": limit}))),
                         "limit")
        self.assertEqual(self.reason(completed(json.dumps({"is_error": True, "result": limit}), 1)), "limit")
        self.assertEqual(self.reason(completed(json.dumps({"is_error": True, "result": "x",
                                                           "api_error_status": 429}))), "limit")
        self.assertEqual(self.reason(completed(json.dumps({"is_error": True, "result": "Claude AI usage limit reached"}))),
                         "limit")
        self.assertEqual(self.reason(completed(json.dumps({"is_error": True, "result": "API Error: overloaded"}))),
                         "is_error")
        self.assertEqual(self.reason(completed("not json", 1)), "exit_nonzero")
        # not marked as an error: words about limits are just words
        self.assertEqual(self.reason(completed(json.dumps({"is_error": False, "result": "a rate limit talk"}), 1)),
                         "exit_nonzero")

    def test_a_plain_text_limit_refusal_is_limit(self):
        limit = "You've hit your 5-hour limit \u00b7 resets 6:10pm (Europe/Warsaw)"
        self.assertEqual(self.reason(completed(limit, 1)), "limit")
        self.assertEqual(self.reason(completed("", 1, "Error: Claude usage limit reached.")), "limit")
        self.assertEqual(self.reason(completed("", 1, "Error: rate limit")), "exit_nonzero")   # never bare
        self.assertEqual(self.reason(completed(limit, 0)), "bad_output")   # exit 0 is not a refusal
        self.assertIn("limit", __import__("magpie.claude", fromlist=["REASONS"]).REASONS)


class ExtractJsonTests(unittest.TestCase):
    def test_plain(self):
        self.assertEqual(extract_json('{"a": 1}'), {"a": 1})

    def test_fenced(self):
        self.assertEqual(extract_json('```json\n{"a": {"b": 2}}\n```'), {"a": {"b": 2}})

    def test_prose_around(self):
        self.assertEqual(extract_json('Sure! {"a": 1} hope that helps'), {"a": 1})

    def test_skips_broken_first_brace(self):
        self.assertEqual(extract_json('{oops} then {"ok": true}'), {"ok": True})

    def test_garbage(self):
        for t in ("", "nothing here", "{not json"):
            with self.assertRaises(ClaudeError) as cm:
                extract_json(t)
            self.assertEqual(cm.exception.reason, "bad_output")


if __name__ == "__main__":
    unittest.main()
