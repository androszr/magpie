"""Bite tests for scripts/check-privacy-strings.py.

Every case runs the guard as a subprocess against doctored plists in a temp
directory, through its path arguments — the real plists are never written. The
one no-argument case reads the real tree and must stay green: it passes through
the skip line while this project has no `ios/` tree.
"""

import os
import plistlib
import subprocess
import sys
import tempfile
import unittest

REPO_ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
SCRIPT = os.path.join(REPO_ROOT, 'scripts', 'check-privacy-strings.py')
SKIP = 'privacy-strings: skipped — no ios/Config in this project\n'
MIC = 'NSMicrophoneUsageDescription'
SPEECH = 'NSSpeechRecognitionUsageDescription'
GOOD = {MIC: 'Dictation needs the microphone.', SPEECH: 'Dictation turns speech into text.'}


def run(*paths: str, cwd: str = REPO_ROOT) -> subprocess.CompletedProcess:
    return subprocess.run(
        [sys.executable, SCRIPT, *paths], capture_output=True, text=True, cwd=cwd
    )


def write(tmpdir: str, name: str, mapping: dict) -> str:
    path = os.path.join(tmpdir, name)
    with open(path, 'wb') as handle:
        plistlib.dump(mapping, handle)
    return path


class CheckPrivacyStringsTests(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.tmp = self._tmp.name

    def tearDown(self) -> None:
        self._tmp.cleanup()

    def pair(self, app: dict, debug: dict) -> tuple[str, str]:
        return write(self.tmp, 'Info.plist', app), write(self.tmp, 'Info-Debug.plist', debug)

    def assertFails(self, result: subprocess.CompletedProcess) -> None:
        self.assertEqual(result.returncode, 1, result.stdout + result.stderr)
        self.assertIn('::error::privacy-strings:', result.stdout)

    def test_both_plists_declare_both_keys_passes_silently(self) -> None:
        result = run(*self.pair(GOOD, dict(GOOD)))
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertEqual(result.stdout, '')
        self.assertEqual(result.stderr, '')

    def test_missing_key_names_the_path(self) -> None:
        app, debug = self.pair(GOOD, {SPEECH: GOOD[SPEECH]})
        result = run(app, debug)
        self.assertFails(result)
        self.assertIn(debug, result.stdout)
        self.assertIn(MIC, result.stdout)

    def test_blank_value_fails(self) -> None:
        result = run(*self.pair(GOOD, {**GOOD, MIC: '  '}))
        self.assertFails(result)
        self.assertIn('is empty', result.stdout)

    def test_non_string_value_fails(self) -> None:
        result = run(*self.pair(GOOD, {**GOOD, MIC: 3}))
        self.assertFails(result)
        self.assertIn('expected a string', result.stdout)

    def test_same_key_with_different_text_fails(self) -> None:
        result = run(*self.pair(GOOD, {**GOOD, MIC: 'Something else.'}))
        self.assertFails(result)
        self.assertIn('differs', result.stdout)

    def test_wrong_number_of_paths_fails(self) -> None:
        app, debug = self.pair(GOOD, dict(GOOD))
        for paths in ((app,), (app, debug, app)):
            result = run(*paths)
            self.assertFails(result)
            self.assertIn('pass exactly two app-plist paths, or none', result.stdout)

    def test_no_arguments_in_a_project_without_ios_skips(self) -> None:
        result = run(cwd=self.tmp)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertEqual(result.stdout, SKIP)
        self.assertEqual(result.stderr, '')

    def test_no_arguments_with_only_one_plist_fails_naming_the_other(self) -> None:
        config = os.path.join(self.tmp, 'ios', 'Config')
        os.makedirs(config)
        write(config, 'Info.plist', GOOD)
        result = run(cwd=self.tmp)
        self.assertFails(result)
        self.assertIn('Info-Debug.plist', result.stdout)
        self.assertEqual(result.stderr, '')

    def test_missing_explicit_paths_still_fail(self) -> None:
        result = run(
            os.path.join(self.tmp, 'nope-a.plist'),
            os.path.join(self.tmp, 'nope-b.plist'),
            cwd=self.tmp,
        )
        self.assertNotEqual(result.returncode, 0)
        self.assertNotIn('skipped', result.stdout)

    def test_no_arguments_checks_the_real_tree_and_passes(self) -> None:
        result = run()
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertEqual(result.stderr, '')
        has_tree = os.path.exists(os.path.join(REPO_ROOT, 'ios', 'Config'))
        self.assertEqual(result.stdout, '' if has_tree else SKIP)


if __name__ == '__main__':
    unittest.main()
