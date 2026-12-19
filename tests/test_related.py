import unittest
from pathlib import Path

from magpie import kb_db, related
from tests.kbhelp import IndexCase


class RelatedTests(IndexCase):
    def rel(self, path, limit=8):
        conn = kb_db.open_index(self.kb)
        try:
            kb_db.refresh(self.kb, conn)
            return related.related(conn, "notes/%s" % Path(path).name, limit)
        finally:
            conn.close()

    def test_rare_vendor_outranks_common_tag(self):
        me = self.note("Me", vendors=["Rarecorp"], tags=["common"], source="https://a.com/1")
        self.note("Vendor match", vendors=["Rarecorp"], source="https://a.com/2")
        self.note("Tag match", tags=["common"], source="https://a.com/3")
        for i in range(5):
            self.note("Other %d" % i, tags=["common"], source="https://a.com/o%d" % i)
        got = self.rel(me)
        self.assertEqual(got[0].title, "Vendor match")
        self.assertIn("vendor:Rarecorp", got[0].shared)

    def test_topics_alone_do_not_relate(self):
        me = self.note("Me", topics=["automation"], source="https://a.com/1")
        self.note("Same topic", topics=["automation"], source="https://a.com/2")
        self.assertEqual(self.rel(me), [])

    def test_never_related_to_itself(self):
        me = self.note("Me", vendors=["X"], source="https://a.com/1")
        self.note("Other", vendors=["X"], source="https://a.com/2")
        self.assertNotIn("Me", [r.title for r in self.rel(me)])

    def test_duplicate_source_flagged_and_first(self):
        me = self.note("Me", vendors=["X"], source="https://a.com/same")
        self.note("Shares", vendors=["X"], source="https://a.com/2")
        self.note("Twin", source="https://a.com/same")
        got = self.rel(me)
        self.assertEqual([(r.title, r.duplicate) for r in got], [("Twin", True), ("Shares", False)])

    def test_url_variants_are_the_same_source(self):
        me = self.note("Me", source="http://www.example.com/page/#top")
        self.note("Twin", source="https://example.com/page")
        self.assertEqual([r.title for r in self.rel(me) if r.duplicate], ["Twin"])

    def test_limit(self):
        me = self.note("Me", vendors=["X"], source="https://a.com/me")
        for i in range(6):
            self.note("N%d" % i, vendors=["X"], source="https://a.com/%d" % i)
        self.assertEqual(len(self.rel(me, 3)), 3)
        self.assertEqual(len(self.rel(me)), 6)

    def test_deterministic_order(self):
        me = self.note("Me", vendors=["X"], source="https://a.com/me")
        self.note("B", vendors=["X"], day="2026-05-01", source="https://a.com/b")
        self.note("A", vendors=["X"], day="2026-05-01", source="https://a.com/a")
        self.note("C", vendors=["X"], day="2026-06-01", source="https://a.com/c")
        first = [r.title for r in self.rel(me)]
        self.assertEqual(first, ["C", "A", "B"])
        self.assertEqual(first, [r.title for r in self.rel(me)])

    def test_note_with_no_facts_has_none(self):
        me = self.note("Me", source="https://a.com/me")
        self.note("Other", vendors=["X"], source="https://a.com/o")
        self.assertEqual(self.rel(me), [])

    def test_unknown_note_has_none(self):
        self.note("Me", vendors=["X"], source="https://a.com/me")
        self.assertEqual(self.rel("nope.md"), [])

    def test_shared_topics_add_to_score(self):
        me = self.note("Me", vendors=["X"], topics=["automation"], source="https://a.com/me")
        self.note("Same", vendors=["X"], topics=["automation"], source="https://a.com/1")
        self.note("Diff", vendors=["X"], topics=["costs-and-invoices"], source="https://a.com/2")
        got = {r.title: r.score for r in self.rel(me)}
        self.assertGreater(got["Same"], got["Diff"])


if __name__ == "__main__":
    unittest.main()
