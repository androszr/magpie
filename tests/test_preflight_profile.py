from __future__ import annotations

import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SKILL = ROOT / ".claude" / "skills" / "buildidea"
PROFILE = SKILL / "PREFLIGHT-mac-python.md"
RUNNER = SKILL / "preflight.sh"
FIXTURES = ROOT / "tests" / "fixtures" / "preflight"

BLOCK_FIXTURES = {
    "block-m2-package.md": "M2",
    "block-m3-python310.md": "M3",
    "block-m5-network.md": "M5",
    "block-m7-cookie-file.md": "M7",
    "block-m8-claude-sdk.md": "M8",
}


@unittest.skipUnless(
    sys.platform == "darwin",
    "the preflight runs only on the Mac; the runner was never proven on another awk",
)
class PreflightProfileTests(unittest.TestCase):
    def run_preflight(self, fixture: str):
        with tempfile.TemporaryDirectory() as d:
            (Path(d) / "PREFLIGHT-CHECKLIST.md").write_text("")
            shutil.copy(PROFILE, d)
            proc = subprocess.run(
                ["bash", str(RUNNER), str(FIXTURES / fixture), d],
                cwd=str(ROOT),
                capture_output=True,
                text=True,
            )
        return proc.returncode, proc.stdout.splitlines()

    def test_ios_profile_is_gone(self):
        self.assertFalse((SKILL / "PREFLIGHT-ios.md").exists(),
                         "PREFLIGHT-ios.md came back (a pack sync re-seeded it?)")
        self.assertTrue(PROFILE.exists())
        profiles = sorted(p.name for p in SKILL.glob("PREFLIGHT-*.md")
                          if p.name != "PREFLIGHT-CHECKLIST.md")
        self.assertEqual(profiles, [PROFILE.name],
                         "the runner reads every profile beside it; another one (a pack seed?) would fire on magpie plans")

    def test_each_block_fixture_fires_its_own_check(self):
        for fixture, check in BLOCK_FIXTURES.items():
            with self.subTest(fixture=fixture):
                code, lines = self.run_preflight(fixture)
                blocks = [l for l in lines if l.startswith("BLOCK:")]
                self.assertEqual(code, 1, lines)
                self.assertEqual(len(blocks), 1, lines)
                self.assertTrue(blocks[0].startswith("BLOCK: " + check), blocks)

    def test_clean_prose_passes_silently(self):
        code, lines = self.run_preflight("clean-prose.md")
        self.assertEqual(code, 0, lines)
        self.assertEqual([l for l in lines if l.startswith(("BLOCK:", "WARN:"))], [])

    def test_warn_only_fixture_warns_without_blocking(self):
        code, lines = self.run_preflight("warn-only.md")
        self.assertEqual(code, 0, lines)
        self.assertFalse([l for l in lines if l.startswith("BLOCK:")], lines)
        self.assertTrue([l for l in lines if l.startswith("WARN: M1")], lines)
        self.assertTrue([l for l in lines if l.startswith("WARN: M12")], lines)

    def test_runner_still_reads_profile_by_glob(self):
        text = RUNNER.read_text()
        self.assertIn("PREFLIGHT-*.md", text)
        self.assertNotIn("PREFLIGHT-ios", text)


if __name__ == "__main__":
    unittest.main()
