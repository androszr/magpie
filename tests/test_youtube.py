import io
import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from magpie import cli, youtube
from magpie.youtube import Reason

ROOT = Path(__file__).resolve().parent.parent
FAKE = ROOT / "tests" / "fakes" / "fake_ytdlp.py"
SECRET = "SECRET-COOKIE-VALUE"
VID = "jNQXAC9IVRw"


class FakeEnv(unittest.TestCase):
    def setUp(self):
        self.dir = Path(tempfile.mkdtemp())
        self.out = self.dir / "out"
        self.argv_log = self.dir / "argv.jsonl"
        self.settings_file = self.dir / "settings" / "settings.json"
        env = {"MAGPIE_SETTINGS": str(self.settings_file),
               "MAGPIE_ANALYTICS_LOG": str(self.dir / "settings" / "events.jsonl"),
               "FAKE_YTDLP_ARGV_LOG": str(self.argv_log),
               "FAKE_YTDLP_MODE": "ok"}
        p = mock.patch.dict(os.environ, env)
        p.start()
        self.addCleanup(p.stop)
        self.settings = {"browser": "chrome", "max_parallel": 2}

    def mode(self, name):
        os.environ["FAKE_YTDLP_MODE"] = name

    def locate(self, name):
        return str(FAKE) if name == "yt-dlp" else None

    def go(self, url="https://youtu.be/%s?si=x&t=3" % VID, **kw):
        kw.setdefault("updater", lambda s, l: None)
        kw.setdefault("sleep", lambda s: None)
        kw.setdefault("wall", lambda: 1e9)
        return youtube.download(url, self.out, settings=self.settings,
                                locate=self.locate, **kw)

    def calls(self):
        if not self.argv_log.exists():
            return []
        return [json.loads(l) for l in self.argv_log.read_text().splitlines()]


class UrlTests(unittest.TestCase):
    def test_every_form_gives_the_same_id(self):
        forms = [
            "https://www.youtube.com/watch?v=%s" % VID,
            "https://m.youtube.com/watch?v=%s" % VID,
            "https://music.youtube.com/watch?v=%s" % VID,
            "https://youtu.be/%s?si=abc&t=42" % VID,
            "https://www.youtube.com/shorts/%s" % VID,
            "https://www.youtube.com/live/%s" % VID,
            "https://www.youtube.com/embed/%s" % VID,
            "https://www.youtube-nocookie.com/embed/%s" % VID,
            "https://www.youtube.com/watch?v=%s&list=PLabc&index=3" % VID,
            "youtube.com/watch?v=%s" % VID,
            "  https://youtu.be/%s \n" % VID,
        ]
        for f in forms:
            self.assertEqual(youtube.parse_video_id(f), VID, f)

    def test_not_a_single_video(self):
        for bad in ["https://www.youtube.com/playlist?list=PLabc",
                    "https://www.youtube.com/@somechannel",
                    "https://www.youtube.com/watch?v=short",
                    "https://vimeo.com/%s" % VID, "", "   ", None,
                    "https://evil.example/watch?v=%s" % VID]:
            self.assertIsNone(youtube.parse_video_id(bad), bad)

    def test_canonical(self):
        self.assertEqual(youtube.canonical_url(VID), "https://www.youtube.com/watch?v=" + VID)


class ArgvTests(unittest.TestCase):
    def build(self, **kw):
        a = dict(ytdlp_path="/x/yt-dlp", video_id=VID, work_dir="/w", browser="firefox",
                 captions_only=False)
        a.update(kw)
        return youtube.build_ytdlp_args(**a)

    def test_signed_in_flags(self):
        argv = self.build()
        i = argv.index("--cookies-from-browser")
        self.assertEqual(argv[i + 1], "firefox")
        for flag in ("--no-playlist", "--ignore-config", "--merge-output-format"):
            self.assertIn(flag, argv)
        self.assertIn("bv*[height<=1080]+ba/b[height<=1080]/b", argv)
        self.assertEqual(argv[-2:], ["--", youtube.canonical_url(VID)])

    def test_never_cookie_file_or_debug(self):
        argv = self.build()
        for bad in ("--cookies", "--verbose", "--print-traffic", "--dump-pages", "--write-pages"):
            self.assertNotIn(bad, argv)

    def test_caption_languages_pinned(self):
        argv = self.build()
        self.assertEqual(argv[argv.index("--sub-langs") + 1], "en,en-orig,.*-orig,-live_chat")

    def test_captions_only(self):
        argv = self.build(captions_only=True)
        self.assertIn("--skip-download", argv)
        self.assertNotIn("-f", argv)

    def test_no_browser_drops_flag(self):
        self.assertNotIn("--cookies-from-browser", self.build(browser=None))

    def test_invalid_browser(self):
        self.assertEqual(youtube.normalize_browser("brave"), ("chrome", "browser_setting_invalid"))
        argv = self.build(browser="brave")
        self.assertEqual(argv[argv.index("--cookies-from-browser") + 1], "chrome")


class ScrubClassifyTests(unittest.TestCase):
    def test_scrub(self):
        text = "Cookie: SAPISID=abc\nERROR: plain\nx-goog-visitor-id: z\n" + "A" * 40 + " tail"
        out = youtube.scrub(text)
        self.assertIn("ERROR: plain", out)
        self.assertNotIn("SAPISID", out)
        self.assertNotIn("x-goog", out)
        self.assertIn("[redacted] tail", out)

    def test_scrub_caps_lines(self):
        out = youtube.scrub("\n".join("line %d" % i for i in range(100)))
        self.assertEqual(len(out.splitlines()), 40)
        self.assertTrue(out.endswith("line 99"))

    def test_extracted_count_read_before_scrub(self):
        self.assertEqual(youtube.cookies_extracted("Extracted 42 cookies from chrome"), 42)
        self.assertEqual(youtube.cookies_extracted("nothing"), 0)

    def test_classify_each_reason(self):
        table = {
            Reason.bot_check: "Sign in to confirm you're not a bot",
            Reason.sign_in_required: "Private video. Sign in",
            Reason.po_token: "requires a GVS PO Token",
            Reason.rate_limited: "HTTP Error 429: Too Many Requests",
            Reason.cookies_unreadable: "could not find chrome cookies database in x",
            Reason.network: "Unable to download webpage: timed out",
            Reason.unavailable: "Video unavailable",
            Reason.unknown: "something new",
        }
        for reason, text in table.items():
            self.assertEqual(youtube.classify(text), reason, text)
        self.assertEqual(youtube.classify("Failed to decrypt with DPAPI"), Reason.cookies_unreadable)


class DownloadTests(FakeEnv):
    def test_first_attempt_is_signed_out(self):
        r = self.go()
        self.assertEqual(r.status, "video")
        self.assertEqual(len(self.calls()), 1)
        self.assertNotIn("--cookies-from-browser", self.calls()[0])
        self.assertFalse(r.cookies_read)
        self.assertNotIn("cookies_not_read", r.warnings)
        self.assertEqual(r.info["webpage_url"], youtube.canonical_url(VID))

    def test_sign_in_read_only_when_youtube_asks_with_the_browser_from_settings(self):
        self.settings["browser"] = "safari"
        self.mode("needs_sign_in")
        r = self.go()
        self.assertEqual(r.status, "video")
        first, second = self.calls()
        self.assertNotIn("--cookies-from-browser", first)
        self.assertEqual(second[second.index("--cookies-from-browser") + 1], "safari")
        self.assertNotIn("--cookies", second)
        self.assertTrue(r.cookies_read)
        self.assertTrue(r.premium_format)

    def test_unreadable_browser_never_blocks_a_public_video(self):
        # The root cause of 2026-12-19: macOS refused Magpie Chrome's folder, and the
        # cookies-first run died before YouTube was asked at all.
        self.mode("cookies_unreadable")
        r = self.go()
        self.assertEqual((r.status, r.reason), ("video", None))
        self.assertEqual(len(self.calls()), 1)

    def test_refused_captions_fetch_the_video_alone(self):
        self.mode("captions_429")
        r = self.go()
        self.assertEqual(r.status, "video")
        self.assertIn("captions_refused", r.warnings)
        first, second = self.calls()
        self.assertIn("--write-subs", first)
        self.assertNotIn("--write-subs", second)
        self.assertNotIn("--cookies-from-browser", second)

    def test_files_land_and_work_folder_goes(self):
        r = self.go()
        self.assertTrue(r.video_path.is_file())
        self.assertTrue(r.info_path.is_file())
        self.assertTrue(r.captions_path.is_file())
        self.assertEqual([p.name for p in self.out.iterdir() if p.name.startswith(".")], [])

    def test_cookies_secret_never_lands(self):
        r = self.go()
        self.assertNotIn(SECRET, json.dumps(r.to_dict()))
        for base in (self.out, self.dir):
            for f in base.rglob("*"):
                self.assertNotIn("cookie", f.name.lower())
                if f.is_file() and f != self.argv_log:
                    self.assertNotIn(SECRET.encode(), f.read_bytes(), str(f))

    def test_info_is_allowlisted(self):
        r = self.go()
        info = json.loads(r.info_path.read_text())
        for gone in ("formats", "http_headers", "cookies", "_version"):
            self.assertNotIn(gone, info)
        self.assertEqual(info["title"], "Fake title")

    def test_secret_absent_from_refusal_detail(self):
        self.mode("bot_check")
        r = self.go()
        self.assertNotIn(SECRET, json.dumps(r.to_dict()))

    def test_refusals_fall_back_to_captions(self):
        cases = {"bot_check": "bot_check", "sign_in": "sign_in_required", "po_token": "po_token",
                 "rate_limited": "rate_limited", "network": "network"}
        for mode, reason in cases.items():
            self.argv_log.unlink() if self.argv_log.exists() else None
            self.mode(mode)
            r = self.go()
            self.assertEqual(r.status, "captions_only", mode)
            self.assertIsNone(r.video_path)
            self.assertEqual(r.reason, reason)
            self.assertIn("video_not_downloaded", r.warnings)
            calls = self.calls()
            self.assertNotIn("--cookies-from-browser", calls[0])
            self.assertIn("--skip-download", calls[-1])
            if mode == "network":  # not a refusal a sign-in gets past: captions, signed out
                self.assertEqual(len(calls), 2)
                self.assertNotIn("--cookies-from-browser", calls[-1])
            else:  # signed out, then signed in, then captions signed in
                self.assertEqual(len(calls), 3)
                self.assertIn("--cookies-from-browser", calls[1])
                self.assertIn("--cookies-from-browser", calls[-1])
            self.assertTrue(r.info_path.is_file())

    def test_captions_refused_matches_only_subtitle_429(self):
        self.assertTrue(youtube.captions_refused(
            "ERROR: Unable to download video subtitles for 'en': HTTP Error 429: Too Many Requests"))
        self.assertFalse(youtube.captions_refused("ERROR: unable to download: HTTP Error 429: Too Many Requests"))
        self.assertFalse(youtube.captions_refused("subtitles written"))

    def test_captions_refused_needs_one_line_naming_both(self):
        self.assertFalse(youtube.captions_refused(
            "WARNING: There are no subtitles for the requested languages\n"
            "ERROR: unable to download video data: HTTP Error 429: Too Many Requests"))
        self.assertFalse(youtube.captions_refused(
            "[info] Writing video subtitles to: /w/ab429cd.en.vtt\n"
            "ERROR: [youtube] ab429cd: Sign in to confirm you're not a bot"))

    def test_args_without_captions(self):
        argv = youtube.build_ytdlp_args("yt-dlp", VID, "/w", "chrome", False, captions=False)
        for flag in ("--write-subs", "--write-auto-subs", "--sub-langs", "--sleep-subtitles"):
            self.assertNotIn(flag, argv)
        self.assertIn("--cookies-from-browser", argv)
        self.assertIn("--write-info-json", argv)
        self.assertIn("--write-subs", youtube.build_ytdlp_args("yt-dlp", VID, "/w", "chrome", False))
        self.assertIn("--write-subs", youtube.build_ytdlp_args("yt-dlp", VID, "/w", "chrome", True, captions=False))

    def test_refused_captions_still_fetch_the_video(self):
        self.mode("subs_refused")
        r = self.go()
        calls = self.calls()
        self.assertEqual(len(calls), 2)
        self.assertIn("--write-subs", calls[0])
        self.assertNotIn("--write-subs", calls[1])
        self.assertNotIn("--skip-download", calls[1])
        self.assertNotIn("--cookies-from-browser", calls[1])  # signed out first, as on main
        self.assertEqual(r.status, "video")
        self.assertIn("captions_refused", r.warnings)
        self.assertIsNone(r.reason)
        self.assertTrue(r.video_path.is_file())
        self.assertNotIn(SECRET, json.dumps(r.to_dict()))

    def test_a_failed_retry_still_falls_back_to_captions(self):
        # The retry (no captions requested) fails with words that classify as unknown.
        self.mode("subs_refused")

        def runner(argv, timeout=None, env=None, **kw):
            proc = subprocess.run(argv, capture_output=True, text=True, env=env)
            if "--write-subs" not in argv and "--skip-download" not in argv:
                for f in Path(argv[argv.index("-o") + 1]).parent.glob("*.mp4"):
                    f.unlink()
                return subprocess.CompletedProcess(argv, 1, "", "ERROR: something odd")
            return proc
        r = youtube.download("https://youtu.be/%s" % VID, self.out, settings=self.settings,
                             locate=self.locate, runner=runner, updater=lambda s, l: None,
                             sleep=lambda s: None, wall=lambda: 1e9)
        self.assertEqual(r.status, "captions_only")
        self.assertEqual(r.reason, "rate_limited")
        self.assertIn("captions_refused", r.warnings)

    def test_unavailable_does_not_fall_back(self):
        self.mode("unavailable")
        r = self.go()
        self.assertEqual((r.status, r.reason), ("failed", "unavailable"))
        self.assertEqual(len(self.calls()), 1)

    def test_fail_all(self):
        self.mode("fail_all")
        r = self.go()
        self.assertEqual(r.status, "failed")
        self.assertEqual(len(self.calls()), 3)

    def test_first_attempt_files_kept_when_captions_retry_is_refused(self):
        self.mode("partial_fail_all")
        r = self.go()
        self.assertEqual(len(self.calls()), 3)
        self.assertEqual((r.status, r.reason), ("captions_only", "po_token"))
        self.assertIn("video_not_downloaded", r.warnings)
        self.assertTrue(r.info_path.is_file())
        self.assertTrue(r.captions_path.is_file())
        self.assertEqual(r.info["title"], "Fake title")

    def test_stale_work_folder_cannot_fake_a_video(self):
        stale = self.out / (".work-%s-old" % VID)
        stale.mkdir(parents=True)
        (stale / (VID + ".mp4")).write_bytes(b"stale")
        self.mode("fail_all")
        r = self.go()
        self.assertEqual(r.status, "failed")
        self.assertIsNone(r.video_path)

    def test_stale_work_folder_swept_when_old(self):
        import time as _t
        old = self.out / ".work-aaaaaaaaaaa-x"
        fresh = self.out / ".work-bbbbbbbbbbb-x"
        target = self.dir / "target"
        target.mkdir()
        (target / "keep").write_text("k")
        link = self.out / ".work-ccccccccccc-x"
        for d in (old, fresh):
            d.mkdir(parents=True)
        os.symlink(str(target), str(link))
        foreign = self.out / ".work-foo"
        foreign.mkdir()
        past = _t.time() - youtube.SWEEP_AGE_S - 60
        os.utime(str(old), (past, past))
        os.utime(str(foreign), (past, past))
        self.go(wall=_t.time)
        self.assertFalse(old.exists())
        self.assertTrue(fresh.exists())
        self.assertTrue(foreign.exists())
        self.assertTrue((target / "keep").exists())

    def test_sweep_age_outlasts_a_live_run(self):
        self.assertGreaterEqual(youtube.SWEEP_AGE_S,
                                youtube.SLOT_WAIT_S + 2 * youtube.RUN_TIMEOUT_S)

    def test_percent_in_out_dir_is_escaped(self):
        argv = youtube.build_ytdlp_args("/x", VID, "/w/%(title)s", "chrome", False)
        template = argv[argv.index("-o") + 1]
        self.assertEqual(template, "/w/%%(title)s/%(id)s.%(ext)s")
        self.out = self.dir / "%(title)s"
        r = self.go()
        self.assertEqual(r.status, "video")
        self.assertTrue(r.video_path.is_file())

    def test_cookies_unreadable_hint(self):
        self.mode("needs_sign_in_unreadable")
        r = self.go()
        self.assertIn("Safe Storage", r.hint)
        self.assertNotIn("Full Disk Access", r.hint)
        for b, needle in (("firefox", "signed in"), ("safari", "Full Disk Access")):
            self.settings["browser"] = b
            h = self.go().hint
            self.assertIn(needle, h)
            self.assertNotIn("Safe Storage", h)
        self.settings["browser"] = "chrome"
        self.assertNotIn(SECRET, r.hint)
        self.mode("ok")
        self.assertEqual(self.go().hint, "")

    def test_not_a_video_raises(self):
        with self.assertRaises(ValueError):
            self.go("https://example.com/x")

    def test_tool_missing(self):
        r = youtube.download(VID, self.out, settings=self.settings, locate=lambda n: None,
                             updater=lambda s, l: None)
        self.assertEqual((r.status, r.reason), ("failed", "tool_missing"))

    def test_update_runs_first(self):
        order = []
        real = self.locate

        def locate(name):
            return real(name)
        r = youtube.download(VID, self.out, settings=self.settings, locate=locate,
                             updater=lambda s, l: order.append(("update", len(self.calls()))),
                             sleep=lambda s: None, wall=lambda: 1e9)
        self.assertEqual(order, [("update", 0)])
        self.assertEqual(r.status, "video")

    def test_update_failure_warns_and_continues(self):
        def boom(s, l):
            raise RuntimeError("x")
        r = self.go(updater=boom)
        self.assertEqual(r.status, "video")
        self.assertIn("ytdlp_update_failed", r.warnings)

    def test_invalid_browser_warning(self):
        self.settings["browser"] = "netscape"
        r = self.go()
        self.assertIn("browser_setting_invalid", r.warnings)

    def test_analytics_has_no_link_or_title(self):
        self.go()
        text = (self.dir / "settings" / "events.jsonl").read_text()
        self.assertIn("video_downloaded", text)
        for s in (VID, "Fake title", "youtu"):
            self.assertNotIn(s, text)

    def test_failed_event(self):
        self.mode("unavailable")
        self.go()
        self.assertIn("video_download_failed", (self.dir / "settings" / "events.jsonl").read_text())


class LockTests(unittest.TestCase):
    def setUp(self):
        self.lock_dir = Path(tempfile.mkdtemp())

    def hold(self):
        code = ("import fcntl,sys,time\n"
                "f=open(sys.argv[1]+'/ytdlp-slot-0.lock','a+')\n"
                "fcntl.flock(f.fileno(),fcntl.LOCK_EX)\n"
                "print('held',flush=True)\ntime.sleep(30)\n")
        proc = subprocess.Popen([sys.executable, "-c", code, str(self.lock_dir)],
                                stdout=subprocess.PIPE, text=True)
        self.addCleanup(lambda: (proc.kill(), proc.wait(), proc.stdout.close()))
        self.assertEqual(proc.stdout.readline().strip(), "held")

    def test_busy_when_only_slot_is_held(self):
        self.hold()
        with self.assertRaises(youtube.SlotBusy):
            with youtube.acquire_slot(1, self.lock_dir, wait_s=0.3):
                pass

    def test_second_slot_free(self):
        self.hold()
        with youtube.acquire_slot(2, self.lock_dir, wait_s=0.3, sleep=lambda s: None,
                                  wall=lambda: 1e9):
            pass

    def test_start_gap_sleeps(self):
        sleeps = []
        (self.lock_dir / "ytdlp-last-start").write_text("1000.0")
        with youtube.acquire_slot(1, self.lock_dir, sleep=sleeps.append, wall=lambda: 1000.0):
            pass
        self.assertEqual(sleeps, [youtube.START_GAP_S])

    def test_no_sleep_when_missing_or_garbage(self):
        sleeps = []
        with youtube.acquire_slot(1, self.lock_dir, sleep=sleeps.append, wall=lambda: 1000.0):
            pass
        (self.lock_dir / "ytdlp-last-start").write_text("not a number")
        with youtube.acquire_slot(1, self.lock_dir, sleep=sleeps.append, wall=lambda: 1000.0):
            pass
        self.assertEqual(sleeps, [])

    def test_slot_released_after_use(self):
        for _ in range(2):
            with youtube.acquire_slot(1, self.lock_dir, wait_s=0.1, sleep=lambda s: None,
                                      wall=lambda: 1e9):
                pass


class CliTests(FakeEnv):
    def setUp(self):
        super().setUp()
        bindir = self.dir / "bin"
        bindir.mkdir()
        os.symlink(str(FAKE), str(bindir / "yt-dlp"))
        self.settings_file.parent.mkdir(parents=True)
        self.settings_file.write_text(json.dumps(
            {"ytdlp_last_update": __import__("datetime").date.today().isoformat()}))
        self.env = dict(os.environ)
        self.env["PATH"] = str(bindir) + os.pathsep + self.env["PATH"]

    def magpie(self, *args):
        return subprocess.run([str(ROOT / "bin" / "magpie")] + list(args), env=self.env,
                              capture_output=True, text=True, stdin=subprocess.DEVNULL)

    def test_hidden_from_help(self):
        r = self.magpie("--help")
        self.assertNotIn("fetch-video", r.stdout + r.stderr)

    def test_hidden_from_error_text(self):
        r = self.magpie("nope")
        self.assertEqual(r.returncode, 2)
        self.assertIn("invalid choice", r.stderr)
        self.assertNotIn("fetch-video", r.stdout + r.stderr)

    def test_fetch_video_json(self):
        r = self.magpie("fetch-video", "https://youtu.be/" + VID, "--out", str(self.out), "--json")
        self.assertEqual(r.returncode, 0, r.stderr)
        data = json.loads(r.stdout)
        self.assertEqual(data["status"], "video")
        self.assertNotIn(SECRET, r.stdout + r.stderr)

    def test_not_a_video_exit_2(self):
        r = self.magpie("fetch-video", "https://example.com/x", "--out", str(self.out))
        self.assertEqual(r.returncode, 2)

    def test_cli_main_in_process(self):
        out, err = io.StringIO(), io.StringIO()
        code = cli.main(["fetch-video", "https://example.com/x", "--out", str(self.out)], out, err)
        self.assertEqual(code, 2)


if __name__ == "__main__":
    unittest.main()
