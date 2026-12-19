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
                                        "--setting-sources", "", "--strict-mcp-config",
                                        "--permission-prompts", "none",
                                        "--tools", "Read"])
        self.assertEqual(call["input"], "the prompt")
        self.assertEqual(call["timeout"], 900)

    def test_no_tools_exact_argv(self):
        runner = FakeRunner(completed(ok_stdout()))
        SubprocessClaude(runner=runner).run("p", no_tools=True, cwd="/empty")
        self.assertEqual(runner.calls[0]["argv"], [
            "claude", "-p", "--output-format", "json", "--setting-sources", "",
            "--strict-mcp-config", "--permission-prompts", "none", "--tools", ""])

    def test_every_mode_loads_no_setting_sources(self):
        for no_tools, dirs in ((True, ()), (False, ()), (False, ["/frames"])):
            runner = FakeRunner(completed(ok_stdout()))
            SubprocessClaude(runner=runner).run("p", no_tools=no_tools, add_dirs=dirs,
                                                cwd="/empty")
            argv = runner.calls[0]["argv"]
            self.assertEqual(argv.count("--setting-sources"), 1)
            self.assertEqual(argv[argv.index("--setting-sources") + 1], "")
            self.assertEqual(argv[4:9], list(ISOLATION_FLAGS))
            for bad in ("--bare", "--settings", "--allowed-tools", "--allowedTools",
                        "--dangerously-skip-permissions", "--permission-mode"):
                self.assertNotIn(bad, argv)

    def test_no_tools_argv_blocks_builtin_tools_mcp_and_prompts(self):
        runner = FakeRunner(completed(ok_stdout()))
        SubprocessClaude(runner=runner).run("p", no_tools=True, cwd="/empty")
        argv = runner.calls[0]["argv"]
        self.assertEqual(argv[argv.index("--tools") + 1], "")
        self.assertIn("--strict-mcp-config", argv)
        self.assertEqual(argv[argv.index("--permission-prompts") + 1], "none")
        self.assertNotIn("--allowed-tools", argv)
        self.assertEqual(runner.calls[0]["cwd"], "/empty")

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
