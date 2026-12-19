import os
import subprocess
import tempfile
from pathlib import Path
import unittest
from datetime import date

from magpie import ytdlp_update
from tests.fakes import FakeRunner, completed
from tests.test_toolpath import make_exe

TODAY = date(2026, 12, 19)


class UpdateTests(unittest.TestCase):
    def setUp(self):
        self.saved = []
        root = tempfile.mkdtemp()
        cellar = os.path.join(root, "Cellar", "yt-dlp", "1")
        os.makedirs(cellar)
        real = make_exe(cellar, "yt-dlp")
        self.brew_path = os.path.join(root, "yt-dlp")
        os.symlink(real, self.brew_path)
        self.plain_path = make_exe(tempfile.mkdtemp(), "yt-dlp")

    def save(self, **kv):
        self.saved.append(kv)

    def locate(self, ytdlp):
        table = {"yt-dlp": ytdlp, "brew": "/fake/brew"}
        return lambda name: table.get(name)

    def go(self, last, runner, ytdlp=None, locate=None):
        return ytdlp_update.maybe_update(
            {"ytdlp_last_update": last}, runner, locate or self.locate(ytdlp), TODAY, self.save)

    def test_recent_does_nothing(self):
        r = FakeRunner()
        out = self.go("2026-12-16", r, self.brew_path)
        self.assertEqual((out.ran, out.ok), (False, True))
        self.assertEqual(r.calls, [])

    def test_exactly_seven_days_is_not_due(self):
        r = FakeRunner()
        self.assertFalse(self.go("2026-12-12", r, self.brew_path).ran)

    def test_brew_upgrade_saves_date(self):
        r = FakeRunner(completed("done"))
        out = self.go("2026-12-11", r, self.brew_path)
        self.assertEqual(r.calls[0]["argv"], ["/fake/brew", "upgrade", "yt-dlp"])
        self.assertEqual(r.calls[0]["timeout"], 300)
        self.assertEqual(self.saved, [{"ytdlp_last_update": "2026-12-19"}])
        self.assertTrue(out.ok)

    def test_non_brew_uses_dash_u(self):
        r = FakeRunner(completed())
        self.go("2026-12-11", r, self.plain_path)
        self.assertEqual(r.calls[0]["argv"], [self.plain_path, "-U"])

    def test_absent_date_runs(self):
        r = FakeRunner(completed())
        self.go(None, r, self.plain_path)
        self.assertEqual(len(r.calls), 1)

    def test_unparseable_date_runs(self):
        r = FakeRunner(completed())
        self.go("garbage", r, self.plain_path)
        self.assertEqual(len(r.calls), 1)

    def test_nonzero_exit_warns_without_saving(self):
        out = self.go(None, FakeRunner(completed(returncode=1)), self.plain_path)
        self.assertEqual((out.ok, out.warning, out.reason),
                         (False, "ytdlp_update_failed", "exit_nonzero"))
        self.assertEqual(self.saved, [])

    def test_runner_raising_never_propagates(self):
        out = self.go(None, FakeRunner(RuntimeError("boom")), self.plain_path)
        self.assertEqual((out.warning, out.reason), ("ytdlp_update_failed", "error"))
        self.assertEqual(self.saved, [])

    def test_timeout_reason(self):
        out = self.go(None, FakeRunner(subprocess.TimeoutExpired("x", 300)), self.plain_path)
        self.assertEqual(out.reason, "timeout")

    def test_not_found(self):
        out = self.go(None, FakeRunner(), None)
        self.assertEqual(out.reason, "not_found")

    def test_brew_missing(self):
        loc = lambda n: self.brew_path if n == "yt-dlp" else None
        out = self.go(None, FakeRunner(), locate=loc)
        self.assertEqual(out.reason, "brew_missing")

    def test_save_failure_never_propagates(self):
        def bad(**kv):
            raise OSError("disk")
        out = ytdlp_update.maybe_update({}, FakeRunner(completed()),
                                        self.locate(self.plain_path), TODAY, bad)
        self.assertTrue(out.ok)

    def test_save_failure_after_success_is_a_distinct_warning(self):
        def bad(**kv):
            raise OSError("disk")
        log = Path(os.environ["MAGPIE_ANALYTICS_LOG"])
        before = log.read_text() if log.exists() else ""
        out = ytdlp_update.maybe_update({}, FakeRunner(completed()),
                                        self.locate(self.plain_path), TODAY, bad)
        self.assertEqual((out.ran, out.ok, out.warning),
                         (True, True, "ytdlp_update_date_not_saved"))
        self.assertNotIn("ytdlp_update_failed", log.read_text()[len(before):])

    def test_default_save_emits_no_settings_changed(self):
        log = Path(os.environ["MAGPIE_ANALYTICS_LOG"])
        before = log.read_text() if log.exists() else ""
        ytdlp_update.default_save(ytdlp_last_update="2026-12-19")
        after = log.read_text() if log.exists() else ""
        self.assertNotIn("settings_changed", after[len(before):])
        self.assertIn("2026-12-19", Path(os.environ["MAGPIE_SETTINGS"]).read_text())


if __name__ == "__main__":
    unittest.main()
