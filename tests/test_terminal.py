import io
import json
import os
import stat
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from magpie import cli, terminal
from tests.fakes import FakeRunner, completed


def run(*argv):
    out, err = io.StringIO(), io.StringIO()
    code = cli.main(list(argv), out, err)
    return code, out.getvalue(), err.getvalue()


class TerminalBase(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.dir = self.tmp.name
        self.kb = os.path.join(self.dir, "my kb")
        self.events = os.path.join(self.dir, "events.jsonl")
        p = mock.patch.dict(os.environ, {
            "MAGPIE_SETTINGS": os.path.join(self.dir, "settings.json"),
            "MAGPIE_ANALYTICS_LOG": self.events})
        p.start()
        self.addCleanup(p.stop)
        Path(os.environ["MAGPIE_SETTINGS"]).write_text(json.dumps({"kb_dir": self.kb}))
        self.ws = Path(self.dir) / "terminal"

    def tracked(self):
        if not os.path.exists(self.events):
            return []
        return [json.loads(l) for l in Path(self.events).read_text().splitlines() if l.strip()]


class PrepareTests(TerminalBase):
    def test_workspace_sits_beside_the_settings_file(self):
        self.assertEqual(terminal.workspace_dir(), self.ws)

    def test_writes_claude_md_skill_and_executable_script(self):
        script = terminal.prepare(self.kb, "/opt/bin/claude", self.ws)
        self.assertEqual(script, self.ws / "open-claude.command")
        self.assertTrue(os.stat(script).st_mode & stat.S_IXUSR)
        body = script.read_text()
        self.assertIn("--permission-mode auto", body)
        self.assertNotIn("--add-dir", body)
        settings = json.loads((self.ws / ".claude" / "settings.json").read_text())
        self.assertEqual(settings, {"permissions": {"additionalDirectories": [self.kb]}})
        self.assertIn("/opt/bin/claude", body)
        self.assertIn("unset ANTHROPIC_API_KEY", body)
        self.assertIn("cd %s" % self.ws, body)
        md = (self.ws / "CLAUDE.md").read_text()
        self.assertIn(self.kb, md)
        self.assertIn("magpie-kb", md)
        skill = (self.ws / ".claude" / "skills" / "magpie-kb" / "SKILL.md").read_text()
        self.assertTrue(skill.startswith("---\nname: magpie-kb\ndescription: "))
        self.assertIn(self.kb, skill)
        self.assertIn("search <words> --json", skill)
        self.assertIn("`archive/<stem>/`", skill)
        self.assertIn("never cite them", skill)
        self.assertIn(str(terminal.BIN), skill)

    def test_rewrites_on_every_launch(self):
        terminal.prepare(self.kb, "/opt/bin/claude", self.ws)
        other = os.path.join(self.dir, "other")
        terminal.prepare(other, "/opt/bin/claude", self.ws)
        skill = (self.ws / ".claude" / "skills" / "magpie-kb" / "SKILL.md").read_text()
        self.assertIn(other, skill)
        self.assertNotIn(self.kb + "`", skill)
        settings = json.loads((self.ws / ".claude" / "settings.json").read_text())
        self.assertEqual(settings["permissions"]["additionalDirectories"], [other])
        self.assertEqual(sorted(p.name for p in self.ws.iterdir()),
                         [".claude", "CLAUDE.md", "open-claude.command"])

    def test_never_writes_into_the_knowledge_base(self):
        terminal.prepare(self.kb, "/opt/bin/claude", self.ws)
        self.assertFalse(os.path.exists(self.kb))


class TerminalCommandTests(TerminalBase):
    def test_opens_terminal_on_the_script(self):
        runner = FakeRunner(completed())
        with mock.patch.object(cli, "OPEN_RUNNER", runner), \
                mock.patch.object(cli.toolpath, "find_tool", return_value="/opt/bin/claude"):
            code, _, err = run("terminal")
        self.assertEqual(code, 0, err)
        self.assertEqual(runner.calls[0]["argv"],
                         ["open", "-a", "Terminal", str(self.ws / "open-claude.command")])
        self.assertTrue(Path(self.kb, "index.md").is_file())
        self.assertEqual([e.get("outcome") for e in self.tracked() if e.get("event") == "kb_terminal_opened"],
                         ["opened"])

    def test_missing_claude_is_an_error_and_opens_nothing(self):
        runner = FakeRunner(completed())
        with mock.patch.object(cli, "OPEN_RUNNER", runner), \
                mock.patch.object(cli.toolpath, "find_tool", return_value=None):
            code, _, err = run("terminal")
        self.assertEqual(code, 1)
        self.assertIn("claude command was not found", err)
        self.assertEqual(runner.calls, [])

    def test_open_failure_exits_1(self):
        with mock.patch.object(cli, "OPEN_RUNNER", FakeRunner(completed(returncode=1))), \
                mock.patch.object(cli.toolpath, "find_tool", return_value="/opt/bin/claude"):
            code, _, err = run("terminal", "--kb", self.kb)
        self.assertEqual(code, 1)
        self.assertIn("Terminal could not be opened", err)


if __name__ == "__main__":
    unittest.main()
