import os
import tempfile
import unittest

from magpie import toolpath


def make_exe(directory, name, mode=0o755):
    path = os.path.join(directory, name)
    with open(path, "w") as fh:
        fh.write("#!/bin/sh\n")
    os.chmod(path, mode)
    return path


class FindToolTests(unittest.TestCase):
    def setUp(self):
        self.a = tempfile.mkdtemp()
        self.b = tempfile.mkdtemp()
        self.empty = tempfile.mkdtemp()

    def test_found_on_path(self):
        p = make_exe(self.a, "yt-dlp")
        self.assertEqual(toolpath.find_tool("yt-dlp", path_env=self.a, known_dirs=[]), p)

    def test_found_in_known_dir(self):
        p = make_exe(self.b, "ffmpeg")
        self.assertEqual(toolpath.find_tool("ffmpeg", path_env=self.empty, known_dirs=[self.b]), p)

    def test_path_wins_over_known_dir(self):
        p = make_exe(self.a, "deno")
        make_exe(self.b, "deno")
        self.assertEqual(toolpath.find_tool("deno", path_env=self.a, known_dirs=[self.b]), p)

    def test_mw_at_injected_path(self):
        p = make_exe(self.b, "mw")
        self.assertEqual(
            toolpath.find_tool("mw", path_env=self.empty, known_dirs=[], mw_path=p), p)

    def test_non_executable_ignored(self):
        make_exe(self.b, "trafilatura", mode=0o644)
        self.assertIsNone(toolpath.find_tool("trafilatura", path_env=self.empty, known_dirs=[self.b]))

    def test_absent_is_none(self):
        self.assertIsNone(toolpath.find_tool("nope-xyz", path_env=self.empty, known_dirs=[self.b]))

    def test_known_dir_tilde_expands(self):
        self.assertIn("~/.local/bin", toolpath.KNOWN_DIRS)
        self.assertIsNone(toolpath.find_tool("nope-xyz", path_env="", known_dirs=["~/.local/bin"]))

    def test_homebrew_install_detection(self):
        cellar = os.path.join(tempfile.mkdtemp(), "Cellar", "yt-dlp", "1")
        os.makedirs(cellar)
        real = make_exe(cellar, "yt-dlp")
        link = os.path.join(self.a, "yt-dlp")
        os.symlink(real, link)
        self.assertTrue(toolpath.is_homebrew_install(link))
        self.assertFalse(toolpath.is_homebrew_install(make_exe(self.b, "yt-dlp")))

    def test_constants(self):
        self.assertEqual(toolpath.BGUTIL_VERSION, "2.0.2")
        self.assertTrue(toolpath.BGUTIL_SERVER_HOME.endswith("bgutil-ytdlp-pot-provider/server"))


if __name__ == "__main__":
    unittest.main()
