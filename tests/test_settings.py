import json
import os
import tempfile
import unittest
from pathlib import Path

from magpie import settings


class SettingsTests(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.mkdtemp()
        self.path = os.path.join(self.dir, "sub", "settings.json")
        self._old = os.environ.get("MAGPIE_SETTINGS")
        os.environ["MAGPIE_SETTINGS"] = self.path

    def tearDown(self):
        os.environ["MAGPIE_SETTINGS"] = self._old

    def write(self, text):
        os.makedirs(os.path.dirname(self.path), exist_ok=True)
        Path(self.path).write_text(text, encoding="utf-8")

    def test_path_honours_env(self):
        self.assertEqual(str(settings.settings_path()), self.path)

    def test_missing_file_gives_defaults(self):
        s, w = settings.load()
        self.assertEqual(s, settings.DEFAULTS)
        self.assertEqual(w, [])

    def test_invalid_json_gives_defaults_and_file_unchanged(self):
        self.write("{not json")
        s, w = settings.load()
        self.assertEqual(s, settings.DEFAULTS)
        self.assertTrue(w)
        self.assertEqual(Path(self.path).read_text(), "{not json")

    def test_non_object_gives_defaults(self):
        self.write("[1, 2]")
        s, w = settings.load()
        self.assertEqual(s, settings.DEFAULTS)
        self.assertTrue(w)

    def test_one_bad_key_keeps_the_others(self):
        self.write(json.dumps({"max_parallel": "lots", "browser": "opera",
                               "transcribe_model": "openai:whisper",
                               "kb_dir": "/x/kb"}))
        s, w = settings.load()
        self.assertEqual(s["max_parallel"], 2)
        self.assertEqual(s["browser"], "chrome")
        self.assertEqual(s["transcribe_model"], settings.DEFAULTS["transcribe_model"])
        self.assertEqual(s["kb_dir"], "/x/kb")
        self.assertEqual(len(w), 3)

    def test_ranges_and_dates(self):
        self.write(json.dumps({"max_parallel": 9, "ytdlp_last_update": "yesterday"}))
        s, _ = settings.load()
        self.assertEqual(s["max_parallel"], 2)
        self.assertIsNone(s["ytdlp_last_update"])
        self.write(json.dumps({"max_parallel": 4, "ytdlp_last_update": "2026-12-19",
                               "transcribe_model": "cloud-fast"}))
        s, _ = settings.load()
        self.assertEqual(s["max_parallel"], 4)
        self.assertEqual(s["ytdlp_last_update"], "2026-12-19")
        self.assertEqual(s["transcribe_model"], settings.DEFAULTS["transcribe_model"])

    def test_bool_is_not_an_int(self):
        self.write(json.dumps({"max_parallel": True}))
        self.assertEqual(settings.load()[0]["max_parallel"], 2)

    def test_unknown_key_survives_save(self):
        self.write(json.dumps({"future_key": {"a": 1}, "browser": "safari"}))
        s, _ = settings.load()
        self.assertEqual(s["future_key"], {"a": 1})
        settings.set_value("max_parallel", "3")
        saved = json.loads(Path(self.path).read_text())
        self.assertEqual(saved["future_key"], {"a": 1})
        self.assertEqual(saved["browser"], "safari")
        self.assertEqual(saved["max_parallel"], 3)

    def test_kb_dir_expands_home(self):
        p = settings.kb_dir({"kb_dir": "~/Somewhere"})
        self.assertEqual(p, Path.home() / "Somewhere")

    def test_save_is_atomic_and_creates_folder(self):
        settings.save({"browser": "safari"})
        self.assertEqual(os.listdir(os.path.dirname(self.path)), ["settings.json"])
        text = Path(self.path).read_text()
        self.assertIn("\n  ", text)

    def test_set_value_rejects_bad_input(self):
        with self.assertRaises(ValueError):
            settings.set_value("browser", "opera")
        with self.assertRaises(ValueError):
            settings.set_value("nope", "1")
        with self.assertRaises(ValueError):
            settings.set_value("max_parallel", "x")
        self.assertFalse(os.path.exists(self.path))

    def test_set_value_coerces_int(self):
        self.assertEqual(settings.set_value("max_parallel", "3"), 3)

    def test_corrupt_file_is_backed_up_then_replaced(self):
        import contextlib, io
        self.write("{broken")
        err = io.StringIO()
        with contextlib.redirect_stderr(err):
            settings.set_value("browser", "safari")
        self.assertEqual(Path(self.path + ".bak").read_bytes(), b"{broken")
        self.assertEqual(json.loads(Path(self.path).read_text()), {"browser": "safari"})
        self.assertIn(".bak", err.getvalue())
        self.write("[1]")
        with contextlib.redirect_stderr(io.StringIO()):
            settings.set_value("browser", "firefox")
        self.assertEqual(Path(self.path + ".bak-2").read_bytes(), b"[1]")
        self.assertEqual(Path(self.path + ".bak").read_bytes(), b"{broken")

    def test_set_keeps_invalid_and_unknown_values_untouched(self):
        self.write(json.dumps({"max_parallel": "lots", "future": [1]}))
        settings.set_value("browser", "safari")
        saved = json.loads(Path(self.path).read_text())
        self.assertEqual(saved, {"max_parallel": "lots", "future": [1], "browser": "safari"})

    def test_cloud_guard_is_case_and_space_insensitive(self):
        for v in ("OpenAI:whisper", " openai:x", "Cloud-x"):
            with self.assertRaises(ValueError):
                settings.coerce("transcribe_model", v)
            self.write(json.dumps({"transcribe_model": v}))
            self.assertEqual(settings.load()[0]["transcribe_model"],
                             settings.DEFAULTS["transcribe_model"])


if __name__ == "__main__":
    unittest.main()
