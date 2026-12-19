import unittest

from magpie import chunks


class ChunkTests(unittest.TestCase):
    def test_empty(self):
        self.assertEqual(chunks.cut(""), [])
        self.assertEqual(chunks.cut("# Transcript: X\n\n[Back to the note](x.md)\n"), [])

    def test_header_lines_dropped(self):
        got = chunks.cut("# Transcript: X\n\n[Back to the note](x.md)\n\nHello there.")
        self.assertEqual([c.text for c in got], ["Hello there."])

    def test_small_paragraphs_packed_to_the_limit(self):
        text = "\n\n".join(["a" * 40] * 5)
        got = chunks.cut(text, max_chars=100)
        self.assertEqual(len(got), 3)
        self.assertTrue(all(len(c.text) <= 100 for c in got))
        self.assertEqual([c.seq for c in got], [0, 1, 2])

    def test_long_paragraph_split_at_sentences(self):
        text = " ".join("Sentence number %d is here." % i for i in range(30))
        got = chunks.cut(text, max_chars=120)
        self.assertGreater(len(got), 3)
        self.assertTrue(all(len(c.text) <= 120 for c in got))
        self.assertTrue(all(c.text.endswith(".") for c in got))

    def test_unbroken_text_split_hard(self):
        got = chunks.cut("x" * 250, max_chars=100)
        self.assertEqual([len(c.text) for c in got], [100, 100, 50])

    def test_timestamps_carried_as_labels(self):
        text = "[00:05] one.\n\n[01:10] two.\n\nno stamp here"
        got = chunks.cut(text, max_chars=15)
        self.assertEqual([c.label for c in got], ["00:05", "01:10", "01:10"])

    def test_hour_timestamps(self):
        got = chunks.cut("[1:02:03] late line")
        self.assertEqual(got[0].label, "1:02:03")

    def test_no_label_without_timestamps(self):
        self.assertEqual(chunks.cut("plain text")[0].label, "")

    def test_deterministic(self):
        text = "\n\n".join("[00:%02d] line %d." % (i, i) for i in range(40))
        self.assertEqual(chunks.cut(text, 200), chunks.cut(text, 200))


if __name__ == "__main__":
    unittest.main()
