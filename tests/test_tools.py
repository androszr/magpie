import subprocess
import unittest

from magpie import tools

from tests.fakes import FakeRunner, completed


class ToolsTests(unittest.TestCase):
    def test_default_runner_runs_a_real_trivial_process(self):
        r = tools.default_runner(["python3", "-c", "import sys; print(sys.stdin.read())"],
                                 input="hi")
        self.assertEqual(r.returncode, 0)
        self.assertEqual(r.stdout.strip(), "hi")

    def test_which(self):
        self.assertIsNone(tools.which("definitely-not-a-tool-xyz"))
        self.assertTrue(tools.which("python3"))

    def test_tool_error_reason(self):
        self.assertEqual(tools.ToolError("x").reason, "x")

    def test_fake_runner_records(self):
        r = FakeRunner(completed("out"))
        p = r(["a", "b"], input="in", env={"K": "v"})
        self.assertEqual(p.stdout, "out")
        self.assertEqual(r.calls[0]["argv"], ["a", "b"])
        self.assertEqual(r.calls[0]["input"], "in")

    def test_fake_runner_raises(self):
        r = FakeRunner(subprocess.TimeoutExpired("x", 1))
        with self.assertRaises(subprocess.TimeoutExpired):
            r(["x"])


if __name__ == "__main__":
    unittest.main()
