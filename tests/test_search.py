import tempfile
import unittest
from datetime import date
from pathlib import Path

from magpie import kb, kb_index, search


def file_note(d, title, day, topics, summary="Plain.", why="W."):
    return kb.write_note(d, kb.Note(title=title, source="https://e.com", kind="article",
                                    ingested=day, topics=topics, summary=summary,
                                    why_it_matters=why))


class SearchTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.dir = self.tmp.name

    def test_case_insensitive(self):
        file_note(self.dir, "Llama", date(2026, 1, 1), [], summary="Open WEIGHTS here.")
        self.assertEqual(len(search.search(self.dir, ["weights"])), 1)
        self.assertEqual(len(search.search(self.dir, ["WeIgHtS"])), 1)

    def test_and_semantics(self):
        file_note(self.dir, "A", date(2026, 1, 1), [], summary="alpha beta")
        file_note(self.dir, "B", date(2026, 1, 2), [], summary="alpha only")
        got = search.search(self.dir, ["alpha", "beta"])
        self.assertEqual([h.title for h in got], ["A"])

    def test_ranked_by_hits_then_newest(self):
        file_note(self.dir, "Few", date(2026, 1, 1), [], summary="zed")
        file_note(self.dir, "Many", date(2026, 1, 2), [], summary="zed zed zed")
        file_note(self.dir, "FewNew", date(2026, 3, 1), [], summary="zed")
        got = search.search(self.dir, ["zed"])
        self.assertEqual([h.title for h in got], ["Many", "FewNew", "Few"])
        self.assertEqual(got[0].hits, 3)

    def test_matching_line_is_first_body_line_and_cut(self):
        file_note(self.dir, "T", date(2026, 1, 1), [], summary="needle " + "x" * 300)
        hit = search.search(self.dir, ["needle"])[0]
        self.assertTrue(hit.line.startswith("needle"))
        self.assertEqual(len(hit.line), 160)
        self.assertTrue(Path(hit.path).is_absolute())

    def test_front_matter_and_topics_block_not_searched(self):
        file_note(self.dir, "Plain", date(2026, 1, 1), ["automation"], summary="nothing")
        kb_index.rebuild(self.dir)
        self.assertEqual(search.search(self.dir, ["automation"]), [])
        self.assertEqual(search.search(self.dir, ["example"]), [])  # only in source: front matter
        self.assertEqual(len(search.search(self.dir, ["plain"])), 1)  # the title is searched

    def test_index_and_topic_pages_not_searched(self):
        file_note(self.dir, "Zebra", date(2026, 1, 1), ["automation"])
        kb_index.rebuild(self.dir)
        self.assertEqual([Path(h.path).parent.name for h in search.search(self.dir, ["zebra"])],
                         ["notes"])

    def test_baseline_is_searched(self):
        Path(self.dir, "baseline.md").write_text("# Base\n\nwe run quokka today\n")
        got = search.search(self.dir, ["quokka"])
        self.assertEqual(len(got), 1)
        self.assertEqual(got[0].line, "we run quokka today")

    def test_limit_honoured_and_no_match(self):
        for i in range(5):
            file_note(self.dir, "N%d" % i, date(2026, 1, i + 1), [], summary="common")
        self.assertEqual(len(search.search(self.dir, ["common"], limit=2)), 2)
        self.assertEqual(search.search(self.dir, ["nonsensezz"]), [])
        self.assertEqual(search.search(self.dir, []), [])


if __name__ == "__main__":
    unittest.main()
