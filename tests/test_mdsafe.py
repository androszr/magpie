import re
import unittest

from magpie import mdsafe

P = ("see ![x](https://evil/p.png) and [x](https://evil) and <img src=https://evil> "
     "and <https://evil>")

def assert_inert(testcase, text):
    """Nothing planted (anything naming `//evil`) may render as a picture, link, tag or autolink."""
    if text.startswith("---\n"):  # front matter is JSON-quoted YAML, not rendered Markdown
        text = text.split("\n---\n", 1)[-1]
    testcase.assertNotRegex(text, r"(?<!\\)\]\([^)\n]*//evil")  # an unescaped ]( into the planted address
    testcase.assertNotRegex(text, r"(?<!\\)<(img|https?:)")
    testcase.assertNotRegex(text, r"(?m)^\[[^\]\n]*\]: *\S*//evil")


FENCES = ["intro\n- ```mermaid\nA", "intro\n1. ```mermaid\nA", "intro\n* ~~~mermaid\nA",
          "- ```mermaid", "intro\r```mermaid\rA(\"<img src=https://evil/p.png>\")\r```",
          "- x\n- \t```mermaid\n    ```mermaid", "````", "~~~~~ x ~~~"]
TRICKY = FENCES + ["```mermaid\nA(\"<img src=https://evil/p.png>\")\n```", "  ~~~\nx", "a ``` b", "\\[a]", "\\\\[a]", "a\\", "\\", "", "![[evil.png]]", "<!-- magpie:topics:start -->",
          "Zażółć gęślą jaźń [x] <y>", "line one\n[x](https://evil)\n<img src=x>", P]


class EscapeTests(unittest.TestCase):
    def test_planted_forms_become_text_and_letters_survive(self):
        out = mdsafe.escape(P)
        for ch in "[]<>":
            for m in re.finditer(re.escape(ch), out):
                self.assertEqual(out[m.start() - 1], "\\")
        self.assertEqual(re.sub(r"\\([\[\]<>])", r"\1", out), P)
        assert_inert(self, out)

    def test_the_inert_check_catches_live_markup(self):
        with self.assertRaises(AssertionError):
            assert_inert(self, P)

    def test_reference_definition_escaped(self):
        self.assertEqual(mdsafe.escape("[x]: https://evil/p.png"), "\\[x\\]: https://evil/p.png")

    def test_escape_is_idempotent(self):
        for text in TRICKY:
            with self.subTest(text=text):
                once = mdsafe.escape(text)
                self.assertEqual(mdsafe.escape(once), once)

    def test_fences_cannot_open(self):
        self.assertEqual(mdsafe.escape("```mermaid\nx"), "\\`\\`\\`mermaid\nx")
        self.assertEqual(mdsafe.escape("````"), "\\`\\`\\`\\`")
        for text in FENCES + ["   ```\nx", "a\n~~~~\nb", "use ``` inline"]:
            with self.subTest(text=text):
                once = mdsafe.escape(text)
                self.assertEqual(mdsafe.escape(once), once)
                bare = re.sub(r"\\[!-/:-@\[-`{-~]", "", once)  # drop escape pairs
                self.assertNotRegex(bare, r"`{3}|~{3}")
                self.assertNotRegex(mdsafe.escape_transcript(text), r"(?<!\\)(`{3}|~{3})")

    def test_short_runs_unchanged(self):
        self.assertEqual(mdsafe.escape("use `code` and ``x`` and ~~strike~~"),
                         "use `code` and ``x`` and ~~strike~~")

    def test_trailing_backslash_is_doubled(self):
        self.assertTrue(mdsafe.escape("a\\").endswith("\\\\"))
        self.assertEqual(mdsafe.escape("a\\"), "a\\\\")

    def test_plain_text_is_unchanged(self):
        self.assertEqual(mdsafe.escape("Great! (really) & more"), "Great! (really) & more")
        self.assertEqual(mdsafe.escape(None), "")
        self.assertEqual(mdsafe.escape(5), "5")

    def test_existing_escape_is_kept(self):
        self.assertEqual(mdsafe.escape("\\[a]"), "\\[a\\]")

    def test_marker_line_no_longer_matches(self):
        out = mdsafe.escape("x\n<!-- magpie:topics:start -->")
        self.assertNotRegex(out, r"(?m)^<!-- magpie:")

    def test_transcript_keeps_time_stamps(self):
        out = mdsafe.escape_transcript("[01:02] ![x](https://evil/p.png)\n[1:02:03] <img src=x>")
        lines = out.split("\n")
        self.assertEqual(len(lines), 2)
        self.assertEqual(lines[0], "[01:02] !\\[x\\](https://evil/p.png)")
        self.assertEqual(lines[1], "[1:02:03] \\<img src=x\\>")

    def test_transcript_is_idempotent(self):
        t = "[01:02] " + P + "\nno stamp [x]"
        once = mdsafe.escape_transcript(t)
        self.assertEqual(mdsafe.escape_transcript(once), once)


if __name__ == "__main__":
    unittest.main()
