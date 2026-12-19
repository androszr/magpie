import os
import subprocess
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SCRIPT = ROOT / "scripts" / "bootstrap.sh"

SHIMS = {
    "brew": '''#!/bin/bash
echo "brew $*" >> "$FAKE_LOG"
case "$1" in
  list) [ -f "$FAKE_STATE/brew-$3" ] ;;
  install) touch "$FAKE_STATE/brew-$2" ;;
  --prefix) echo "$FAKE_STATE" ;;
esac
''',
    "curl": '''#!/bin/bash
echo "curl $*" >> "$FAKE_LOG"
while [ $# -gt 0 ]; do [ "$1" = "-o" ] && : > "$2"; shift; done
''',
    "git": '''#!/bin/bash
echo "git $*" >> "$FAKE_LOG"
if [ "$1" = "-C" ]; then
  [ "$3" = "describe" ] && [ -d "$2/server" ] && echo 2.0.2
  [ "$3" = "rev-parse" ] && [ -d "$2/server" ] && echo "${FAKE_COMMIT:-$GOOD_COMMIT}"
  exit 0
fi
if [ "$1" = "clone" ]; then
  for last; do :; done
  mkdir -p "$last/server"
fi
''',
    "deno": '''#!/bin/bash
echo "deno $*" >> "$FAKE_LOG"
mkdir -p node_modules
''',
    "shasum": '''#!/bin/bash
echo "${FAKE_SHA:-$GOOD_SHA}  $3"
''',
    "unzip": '''#!/bin/bash
echo "unzip $*" >> "$FAKE_LOG"
''',
}


class BootstrapTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.extra_env = {}
        self.bin = os.path.join(self.tmp, "bin")
        os.makedirs(self.bin)
        self.home = os.path.join(self.tmp, "home")
        os.makedirs(self.home)
        self.state = os.path.join(self.tmp, "state")
        os.makedirs(self.state)
        self.log = os.path.join(self.tmp, "log.txt")
        Path(self.log).write_text("")
        for name, body in SHIMS.items():
            p = os.path.join(self.bin, name)
            Path(p).write_text(body)
            os.chmod(p, 0o755)

    def script_value(self, name):
        for line in SCRIPT.read_text().splitlines():
            if line.startswith(name + "="):
                return line.split("=", 1)[1]

    def env(self, path):
        return {"GOOD_SHA": self.script_value("BGUTIL_ZIP_SHA256"),
                "GOOD_COMMIT": self.script_value("BGUTIL_COMMIT"),
                **self.extra_env,
                "PATH": path, "HOME": self.home, "FAKE_LOG": self.log,
                "FAKE_STATE": self.state, "MAGPIE_BOOTSTRAP_SKIP_DOCTOR": "1",
                "MAGPIE_BREW_CANDIDATES": ""}

    def run_script(self, path=None):
        return subprocess.run(["/bin/bash", str(SCRIPT)], env=self.env(path or self.bin + ":/usr/bin:/bin"),
                              capture_output=True, text=True, timeout=60)

    def lines(self):
        return Path(self.log).read_text().splitlines()

    def test_syntax(self):
        self.assertEqual(subprocess.run(["bash", "-n", str(SCRIPT)]).returncode, 0)

    def test_first_run_installs_everything(self):
        r = self.run_script()
        self.assertEqual(r.returncode, 0, r.stderr)
        lines = self.lines()
        self.assertEqual(len([l for l in lines if l.startswith("brew install ")]), 4)
        curls = [l for l in lines if l.startswith("curl ")]
        self.assertEqual(len(curls), 1)
        self.assertIn("/releases/download/2.0.2/bgutil-ytdlp-pot-provider.zip", curls[0])
        clones = [l for l in lines if l.startswith("git clone ")]
        self.assertEqual(len(clones), 1)
        self.assertIn("--branch 2.0.2", clones[0])
        self.assertEqual(len([l for l in lines if l.startswith("deno install")]), 1)
        zip_path = Path(self.home, ".config", "yt-dlp", "plugins", "bgutil-ytdlp-pot-provider.zip")
        self.assertTrue(zip_path.exists())

    def test_second_run_changes_nothing(self):
        self.assertEqual(self.run_script().returncode, 0)
        Path(self.log).write_text("")
        r = self.run_script()
        self.assertEqual(r.returncode, 0, r.stderr)
        lines = self.lines()
        for prefix in ("brew install", "curl ", "git clone", "deno install"):
            self.assertEqual([l for l in lines if l.startswith(prefix)], [], prefix)
        self.assertIn("ok yt-dlp", r.stdout)

    def test_mismatched_zip_is_refused(self):
        self.extra_env = {"FAKE_SHA": "0" * 64}
        r = self.run_script()
        self.assertEqual(r.returncode, 1)
        self.assertIn("checksum mismatch", r.stdout)
        plugins = Path(self.home, ".config", "yt-dlp", "plugins")
        self.assertFalse((plugins / ".bgutil-version").exists())
        self.assertFalse((plugins / "bgutil-ytdlp-pot-provider.zip").exists())
        self.assertEqual([l for l in self.lines() if l.startswith("deno install")], [])

    def test_mismatched_commit_is_refused_before_deno(self):
        self.extra_env = {"FAKE_COMMIT": "f" * 40}
        r = self.run_script()
        self.assertNotEqual(r.returncode, 0)
        self.assertIn("commit mismatch", r.stdout)
        self.assertEqual([l for l in self.lines() if l.startswith("deno install")], [])

    def test_no_homebrew_exits_1_with_hint(self):
        empty = os.path.join(self.tmp, "empty")
        os.makedirs(empty)
        r = self.run_script(path=empty + ":/usr/bin:/bin")
        self.assertEqual(r.returncode, 1)
        self.assertIn("Homebrew is required", r.stdout)
        self.assertEqual(self.lines(), [])

    def test_paths_with_spaces_are_quoted(self):
        self.run_script()
        self.assertTrue(Path(self.home, "Library", "Application Support", "Magpie", "tools",
                             "bgutil-ytdlp-pot-provider", "server", "node_modules").is_dir())


if __name__ == "__main__":
    unittest.main()
