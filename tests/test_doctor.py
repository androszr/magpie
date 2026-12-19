import json
import os
import subprocess
import tempfile
import unittest
from datetime import date
from pathlib import Path

from magpie import doctor
from tests.fakes import completed

FIXTURE = Path(__file__).parent / "fixtures" / "tools" / "mw_models_list.txt"
TODAY = date(2026, 12, 19)


class Rig:
    """A fake runner keyed by argv suffix and a fake locator."""

    def __init__(self, tools=None, answers=None):
        self.tools = dict(tools) if tools is not None else {n: "/bin/" + n for n in (
            "claude", "yt-dlp", "ffmpeg", "ffprobe", "deno", "mw", "trafilatura")}
        self.answers = {
            ("/bin/claude", "--version"): completed("2.1.0 (Claude Code)"),
            ("/bin/yt-dlp", "--version"): completed("2026.12.12\n"),
            ("/bin/yt-dlp", "-v"): completed("", 2, "[debug] PO Token Providers: bgutil:script-deno-2.0.2\n"),
            ("/bin/ffmpeg", "-version"): completed("ffmpeg version 7.1 Copyright\n"),
            ("/bin/ffprobe", "-version"): completed("ffprobe version 7.1 Copyright\n"),
            ("/bin/deno", "--version"): completed("deno 2.9.9 (stable)\n"),
            ("/bin/mw", "version"): completed("16.1\n"),
            ("/bin/mw", "models"): completed(FIXTURE.read_text(encoding="utf-8")),
            ("/bin/trafilatura", "--version"): completed("trafilatura 2.4.0\n"),
        }
        self.answers.update(answers or {})
        self.calls = []

    def runner(self, argv, *, input=None, timeout=None, env=None):
        self.calls.append(list(argv))
        key = (argv[0], argv[1]) if len(argv) > 1 else (argv[0],)
        r = self.answers[key]
        if isinstance(r, BaseException):
            raise r
        return r

    def locate(self, name):
        return self.tools.get(name)

    def run(self, settings=None, plugin_dirs=None, server_home=None, apps=True):
        s = {"browser": "chrome", "transcribe_model": "parakeet-pro:nvidia_parakeet-v3_494MB",
             "ytdlp_last_update": "2026-12-18"}
        s.update(settings or {})
        home = server_home if server_home is not None else self.provider_home()
        return doctor.run_checks(self.runner, self.locate, s, today=TODAY,
                                 plugin_dirs=plugin_dirs if plugin_dirs is not None else [],
                                 server_home=home, app_exists=lambda p: apps)

    def provider_home(self):
        d = tempfile.mkdtemp()
        os.makedirs(os.path.join(d, "node_modules"))
        return d


def by_name(checks):
    return {c.name: c for c in checks}


class DoctorTests(unittest.TestCase):
    def test_all_found(self):
        checks = Rig().run()
        self.assertEqual(doctor.exit_code(checks), 0)
        self.assertEqual({c.status for c in checks}, {"found"})
        self.assertIn("All required tools found.", doctor.render_text(checks))

    def test_ffmpeg_missing_exits_1_with_hint(self):
        rig = Rig()
        del rig.tools["ffmpeg"]
        checks = rig.run()
        self.assertEqual(doctor.exit_code(checks), 1)
        self.assertIn("brew install ffmpeg", by_name(checks)["ffmpeg"].hint)
        self.assertIn("Missing required tools: ffmpeg.", doctor.render_text(checks))

    def test_plugin_missing_is_warn_exit_0(self):
        rig = Rig(answers={("/bin/yt-dlp", "-v"): completed("", 2, "[debug] Python 3.13\n")})
        checks = rig.run()
        self.assertEqual(by_name(checks)["pot-plugin"].status, "warn")
        self.assertEqual(doctor.exit_code(checks), 0)

    def test_plugin_zip_fallback_when_header_has_no_plugin_line(self):
        d = tempfile.mkdtemp()
        Path(d, "bgutil-ytdlp-pot-provider.zip").write_bytes(b"")
        rig = Rig(answers={("/bin/yt-dlp", "-v"): completed("", 2, "[debug] Python 3.13\n")})
        self.assertEqual(by_name(rig.run(plugin_dirs=[d]))["pot-plugin"].status, "found")

    def test_provider_missing_warns(self):
        checks = Rig().run(server_home=tempfile.mkdtemp())
        self.assertEqual(by_name(checks)["pot-provider"].status, "warn")

    def test_old_deno_and_old_node_is_missing(self):
        rig = Rig(answers={("/bin/deno", "--version"): completed("deno 1.46.0\n"),
                           ("/bin/node", "--version"): completed("v20.1.0\n")})
        rig.tools["node"] = "/bin/node"
        c = by_name(rig.run())["js-runtime"]
        self.assertEqual(c.status, "missing")
        self.assertTrue(c.required)

    def test_node_22_without_deno_is_found(self):
        rig = Rig(answers={("/bin/node", "--version"): completed("v22.3.0\n")})
        del rig.tools["deno"]
        rig.tools["node"] = "/bin/node"
        c = by_name(rig.run())["js-runtime"]
        self.assertEqual((c.status, c.detail), ("found", "node"))

    def test_parse_mw_models_fixture(self):
        rows = doctor.parse_mw_models(FIXTURE.read_text(encoding="utf-8"))
        self.assertEqual(len(rows), 2)
        self.assertEqual([r[0] for r in rows], [
            "whisperkit:openai_whisper-large-v3-v20240930", "parakeet-pro:nvidia_parakeet-v3_494MB"])
        self.assertEqual([r[2] for r in rows], [False, True])

    def test_cloud_only_mw_is_missing(self):
        text = "  ID  NAME  SIZE\n\u25b8 openai:whisper-1  Whisper cloud  -\n"
        rig = Rig(answers={("/bin/mw", "models"): completed(text)})
        c = by_name(rig.run())["mw"]
        self.assertEqual(c.status, "missing")
        self.assertIn("local model", c.hint)

    def test_probe_timeout_did_not_answer(self):
        rig = Rig(answers={("/bin/ffmpeg", "-version"): subprocess.TimeoutExpired("ffmpeg", 15)})
        c = by_name(rig.run())["ffmpeg"]
        self.assertEqual((c.status, c.detail), ("missing", "did not answer"))

    def test_json_line(self):
        checks = Rig().run()
        text = doctor.render_json(checks)
        self.assertEqual(len(text.splitlines()), 1)
        d = json.loads(text)
        self.assertEqual((d["event"], d["ok"], len(d["tools"])), ("doctor", True, 11))

    def test_json_ok_false_when_required_missing(self):
        rig = Rig()
        del rig.tools["claude"]
        self.assertFalse(json.loads(doctor.render_json(rig.run()))["ok"])

    def test_browser_only_checks_the_app_bundle(self):
        rig = Rig()
        checks = rig.run(apps=False)
        self.assertEqual(by_name(checks)["browser"].status, "warn")
        self.assertEqual(doctor.exit_code(checks), 0)
        for argv in rig.calls:
            self.assertNotIn("chrome", " ".join(argv).lower())

    def test_transcribe_model_not_listed_warns(self):
        c = by_name(Rig().run(settings={"transcribe_model": "parakeet:nope"}))["transcribe-model"]
        self.assertEqual(c.status, "warn")

    def test_update_due_in_yt_dlp_detail(self):
        self.assertIn("update due", by_name(Rig().run(settings={"ytdlp_last_update": None}))["yt-dlp"].detail)
        self.assertNotIn("update due", by_name(Rig().run())["yt-dlp"].detail)

    def test_parse_version(self):
        self.assertEqual(doctor.parse_version("ffmpeg", "ffmpeg version 7.1 Copyright"), "7.1")
        self.assertEqual(doctor.parse_version("node", "v22.3.0\n"), "22.3.0")

    def test_real_ytdlp_header_shows_plugin_loaded(self):
        text = (Path(__file__).parent / "fixtures" / "tools" / "ytdlp_verbose_header.txt").read_text()
        self.assertTrue(doctor.plugin_loaded(text))
        self.assertFalse(doctor.plugin_loaded(text.replace("bgutil", "other")))

    def test_bgutil_on_a_command_line_config_line_is_not_a_plugin(self):
        self.assertFalse(doctor.plugin_loaded("[debug] Command-line config: ['--proxy', 'bgutil']"))

    def test_plugin_loaded_parser(self):
        self.assertTrue(doctor.plugin_loaded("[debug] PO Token Providers: bgutil:script-deno-2.0.2"))
        self.assertFalse(doctor.plugin_loaded("[debug] nothing"))


if __name__ == "__main__":
    unittest.main()
