import json
import os
import signal
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent

DRIVER = r'''
import os, sys, time, tempfile, shutil
from magpie import cli, ingest

def slow(source, kb_dir, role, emitter, settings):
    work = tempfile.mkdtemp(prefix="magpie-cancel-test-", dir=os.environ["WORK_PARENT"])
    try:
        emitter.progress("fetching", "slow")
        sys.stdout.flush()
        time.sleep(60)
    finally:
        shutil.rmtree(work, ignore_errors=True)

ingest.INGESTERS.clear()
ingest.register("article", slow)
raise SystemExit(cli.main(sys.argv[1:]))
'''


class CancelTests(unittest.TestCase):
    def test_sigterm_gives_a_cancelled_result_and_cleans_up(self):
        tmp = tempfile.mkdtemp()
        kb = os.path.join(tmp, "kb")
        env = dict(os.environ, WORK_PARENT=tmp, PYTHONPATH=str(ROOT),
                   MAGPIE_SETTINGS=os.path.join(tmp, "settings.json"),
                   MAGPIE_ANALYTICS_LOG=os.path.join(tmp, "events.jsonl"))
        proc = subprocess.Popen(
            [sys.executable, "-c", DRIVER, "ingest", "https://example.com/a", "--json", "--kb", kb],
            stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, env=env, cwd=tmp)
        try:
            seen = []
            while True:
                line = proc.stdout.readline()
                self.assertTrue(line, "the process ended before it reported fetching")
                seen.append(json.loads(line))
                if seen[-1].get("stage") == "fetching":
                    break
            proc.send_signal(signal.SIGTERM)
            out, _ = proc.communicate(timeout=15)
        finally:
            if proc.poll() is None:
                proc.kill()
                proc.wait()
        last = json.loads(out.strip().splitlines()[-1])
        self.assertEqual((last["event"], last["status"], last["error"]), ("result", "failed", "cancelled"))
        self.assertEqual(proc.returncode, 1)
        self.assertFalse(os.path.exists(kb), "no note folder may appear")
        self.assertEqual([n for n in os.listdir(tmp) if n.startswith("magpie-cancel-test-")], [])


if __name__ == "__main__":
    unittest.main()
