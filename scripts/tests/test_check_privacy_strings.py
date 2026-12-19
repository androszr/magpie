"""Bite tests for scripts/check-privacy-strings.py.

Every case runs the guard as a subprocess against doctored plists in a temp
directory. The one real-tree case must stay green, with or without `ios/`.
"""

import os
import plistlib
import subprocess
import sys
import tempfile
import unittest

REPO_ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
SCRIPT = os.path.join(REPO_ROOT, 'scripts', 'check-privacy-strings.py')
SKIP_LINE = 'privacy-strings: skipped (no ios/ app in this tree)'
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

    def pair(self, first: dict, second: dict) -> tuple[str, str]:
        return write(self.tmp, 'A.plist', first), write(self.tmp, 'B.plist', second)

    def test_identical_pair_passes_silently(self) -> None:
        result = run(*self.pair(GOOD, dict(GOOD)))
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertEqual(result.stdout, '')
        self.assertEqual(result.stderr, '')

    def test_missing_speech_key_fails_naming_file_and_key(self) -> None:
        first, second = self.pair(GOOD, {MIC: GOOD[MIC]})
        result = run(first, second)
        self.assertEqual(result.returncode, 1, result.stdout + result.stderr)
        self.assertIn(second, result.stdout)
        self.assertIn(SPEECH, result.stdout)

    def test_differing_values_fail(self) -> None:
        other = dict(GOOD)
        other[MIC] = 'Something else.'
        result = run(*self.pair(GOOD, other))
        self.assertEqual(result.returncode, 1, result.stdout + result.stderr)
        self.assertIn('differs', result.stdout)

    def test_blank_string_fails(self) -> None:
        blank = dict(GOOD)
        blank[SPEECH] = '   '
        result = run(*self.pair(blank, blank))
        self.assertEqual(result.returncode, 1, result.stdout + result.stderr)
        self.assertIn('is empty', result.stdout)

    def test_one_path_is_refused(self) -> None:
        first, _ = self.pair(GOOD, GOOD)
        result = run(first)
        self.assertEqual(result.returncode, 1, result.stdout + result.stderr)
        self.assertIn('pass exactly two app-plist paths, or none', result.stdout)

    def test_no_arguments_checks_the_real_tree_and_passes(self) -> None:
        result = run()
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        if os.path.isdir(os.path.join(REPO_ROOT, 'ios')):
            self.assertEqual(result.stdout, '')
        else:
            self.assertEqual(result.stdout, SKIP_LINE + '\n')
        self.assertEqual(result.stderr, '')

    def test_no_arguments_without_ios_skips_with_one_line(self) -> None:
        result = run(cwd=self.tmp)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertEqual(result.stdout, SKIP_LINE + '\n')
        self.assertEqual(result.stderr, '')

    def test_no_arguments_with_empty_ios_still_fails(self) -> None:
        os.makedirs(os.path.join(self.tmp, 'ios'))
        result = run(cwd=self.tmp)
        self.assertNotEqual(result.returncode, 0)
        self.assertNotIn('skipped', result.stdout)

    def test_explicit_missing_file_still_fails(self) -> None:
        result = run(os.path.join(self.tmp, 'nope-a'), os.path.join(self.tmp, 'nope-b'), cwd=self.tmp)
        self.assertNotEqual(result.returncode, 0)
        self.assertNotIn('skipped', result.stdout)

    def test_no_arguments_with_ios_tree_runs_default_paths(self) -> None:
        config = os.path.join(self.tmp, 'ios', 'Config')
        os.makedirs(config)
        write(config, 'Info.plist', GOOD)
        write(config, 'Info-Debug.plist', GOOD)
        result = run(cwd=self.tmp)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertEqual(result.stdout, '')


if __name__ == '__main__':
    unittest.main()
