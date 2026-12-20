"""gate.sh baseline/classify decide "did it run at baseline" from the runner's
own summary in that id's own output, never from error words."""
import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
GATE = ROOT / ".claude" / "skills" / "buildidea" / "gate.sh"

RUNNER = '''import json, os, sys
out, code = json.load(open(os.environ["FAKE_RUNS"]))[sys.argv[-1]]
sys.stdout.write(out)
sys.exit(code)
'''

DOTTED = "test_check_guard.CheckGuardTests.test_no_arguments_checks_the_real_tree_and_passes"
NO_SUCH_FILE = (
    f"ERROR: test_no_arguments_checks_the_real_tree_and_passes (test_check_guard.CheckGuardTests)\n"
    "FileNotFoundError: [Errno 2] No such file or directory: 'ios/Config/App.plist'\n"
    "\nRan 1 test in 0.001s\n\nFAILED (errors=1)\n"
)
NO_SUCH_FILE_RUN = [NO_SUCH_FILE, 1]


class GateBaselineTests(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())
        self.scratch = self.tmp / "work" / "scratch"
        (self.scratch / "baseline").mkdir(parents=True)
        (self.scratch / "baseline" / ".git").write_text("")
        (self.scratch / "ship-delta-paths.txt").write_text("")
        (self.scratch / "pre-ship-status.txt").write_text("")
        (self.tmp / "fake_runner.py").write_text(RUNNER)
        self.addCleanup(shutil.rmtree, self.tmp, True)

    def run_gate(self, verb, runs, ids, cmd=None, unset=False):
        (self.tmp / "runs.json").write_text(json.dumps(runs))
        env = dict(os.environ)
        env.update(SCRATCH=str(self.scratch), FAKE_RUNS=str(self.tmp / "runs.json"),
                   GIT_CEILING_DIRECTORIES=str(self.tmp))
        env.pop("SHIP_BASELINE_CMD", None)
        if not unset:
            env["SHIP_BASELINE_CMD"] = cmd or f'"{sys.executable}" "{self.tmp / "fake_runner.py"}" {{id}}'
        p = subprocess.run(["bash", str(GATE), verb, *ids], cwd=self.tmp / "work",
                           env=env, capture_output=True, text=True, timeout=60)
        return p.stdout

    def verdicts(self, runs, ids=None, **kw):
        ids = ids or list(runs)
        out = self.run_gate("baseline", runs, ids, **kw)
        return [l for l in out.splitlines() if not l.startswith("baseline log")], out

    def test_unittest_failure_with_no_such_file_is_pre_existing(self):
        lines, _ = self.verdicts({DOTTED: NO_SUCH_FILE_RUN})
        self.assertTrue(lines[0].startswith(f"PRE-EXISTING {DOTTED} ("), lines)
        self.assertIn(DOTTED, (self.scratch / "pre-existing.txt").read_text().split())

    def test_pytest_failure_with_not_found_is_pre_existing(self):
        r = {"t": ["E   FileNotFoundError: x not found\n=== 1 failed in 0.12s ===\n", 1]}
        lines, _ = self.verdicts(r)
        self.assertTrue(lines[0].startswith("PRE-EXISTING t ("), lines)

    def test_did_not_run_shapes_are_unavailable(self):
        runs = {
            "pytest_zero": ["collected 0 items\n=== no tests ran in 0.01s ===\n", 5],
            "unittest_zero": ["Ran 0 tests in 0.000s\n\nNO TESTS RAN\n", 5],
            "unittest_zero_ok": ["Ran 0 tests in 0.000s\n\nOK\n", 0],
            "empty": ["", 1],
            "cmd_missing": ["bash: pytest: command not found\n", 127],
            "added_test": ["ERROR: test_x (unittest.loader._FailedTest.test_x)\nAttributeError: x\n"
                           "Ran 1 test in 0.000s\n\nFAILED (errors=1)\n", 1],
            "collect_err": ["ERROR collecting tests/test_x.py\n=== 1 error in 0.10s ===\n"
                            "Interrupted: 1 error during collection\n", 2],
        }
        lines, _ = self.verdicts(runs)
        self.assertEqual(len(lines), len(runs))
        for line in lines:
            self.assertTrue(line.startswith("UNAVAILABLE "), line)
            self.assertTrue(line.endswith("(did not run at baseline: treat as yours)"), line)

    def test_one_ids_output_never_flips_another(self):
        a = ["No such file or directory\n", 1]
        b = ["FAILED test\nRan 1 test in 0.001s\n\nFAILED (failures=1)\n", 1]
        lines, _ = self.verdicts({"a": a, "b": b}, ["a", "b"])
        self.assertTrue(lines[0].startswith("UNAVAILABLE a"), lines)
        self.assertTrue(lines[1].startswith("PRE-EXISTING b"), lines)
        lines, _ = self.verdicts({"a": NO_SUCH_FILE_RUN, "b": b}, ["a", "b"])
        self.assertTrue(lines[0].startswith("PRE-EXISTING a"), lines)
        self.assertTrue(lines[1].startswith("PRE-EXISTING b"), lines)

    def test_swift_failures_are_pre_existing(self):
        runs = {
            "xctest": ["Test Suite 'All tests' failed.\n"
                       "\t Executed 1 test, with 1 failure (0 unexpected) in 0.003 (0.004) seconds\n", 1],
            "swift_testing": ["\u2718 Test run with 1 test failed after 0.001 seconds with 1 issue.\n", 1],
            "both": ["\t Executed 0 tests, with 0 failures (0 unexpected) in 0.000 (0.001) seconds\n"
                     "\u2718 Test run with 1 test failed after 0.001 seconds with 1 issue.\n", 1],
        }
        lines, _ = self.verdicts(runs)
        for line in lines:
            self.assertTrue(line.startswith("PRE-EXISTING "), line)

    def test_swift_nothing_ran_is_unavailable(self):
        runs = {
            "no_match": ["warning: No matching test cases were run\n"
                         "\t Executed 0 tests, with 0 failures (0 unexpected) in 0.000 (0.000) seconds\n", 1],
            "build_failed": ["error: fatalError\nerror: compile command failed\n", 1],
        }
        lines, _ = self.verdicts(runs)
        for line in lines:
            self.assertTrue(line.startswith("UNAVAILABLE "), line)

    def test_green_run_is_yours(self):
        lines, _ = self.verdicts({"g": ["Ran 1 test in 0.001s\n\nOK\n", 0]})
        self.assertEqual(lines, ["YOURS g (green at baseline)"])

    def test_same_failure_same_verdict_under_both_command_forms(self):
        py, fake = sys.executable, self.tmp / "fake_runner.py"
        forms = [f'"{py}" "{fake}" -k {{id}}', f'"{py}" "{fake}" {{id}}']
        for cmd in forms:
            lines, _ = self.verdicts({DOTTED: NO_SUCH_FILE_RUN}, cmd=cmd)
            self.assertTrue(lines[0].startswith("PRE-EXISTING "), (cmd, lines))

    def test_classify_reports_pre_existing_end_to_end(self):
        out = self.run_gate("classify", {DOTTED: NO_SUCH_FILE_RUN}, [DOTTED])
        self.assertTrue(any(l.startswith(f"PRE-EXISTING {DOTTED}") for l in out.splitlines()), out)

    def test_unset_command_is_still_unavailable(self):
        lines, _ = self.verdicts({"t": ["", 0]}, unset=True)
        self.assertEqual(lines, ["UNAVAILABLE t (SHIP_BASELINE_CMD is not set: treat as yours)"])

    def test_log_keeps_each_ids_section(self):
        runs = {"a": ["Ran 1 test in 0s\nOK\n", 0], "b": NO_SUCH_FILE_RUN}
        _, out = self.verdicts(runs, ["a", "b"])
        log = Path(out.strip().splitlines()[-1].split(" ", 2)[2]).read_text()
        self.assertIn("=== a\nRan 1 test in 0s\nOK\n=== b\n", log)
        self.assertIn("No such file or directory", log)
        self.assertEqual(list(self.scratch.glob(".baseline-part*")), [])


if __name__ == "__main__":
    unittest.main()
