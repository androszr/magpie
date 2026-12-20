import os
import sqlite3
import time
import unittest
from pathlib import Path
from unittest import mock

from magpie import kb_db, search
from tests.kbhelp import IndexCase, add_note


def titles(report):
    return [h.title for h in report.hits]


class IndexTests(IndexCase):
    def find(self, *terms, **filters):
        return search.find(self.kb, list(terms), filters, 20)

    def test_english_endings(self):
        self.note("Cost review", summary="The invoice grew.")
        self.assertEqual(titles(self.find("invoices")), ["Cost review"])

    def test_polish_endings_prefix(self):
        self.note("Sklepy", summary="Rollout w sklepach i sklepów.")
        self.note("Faktury", summary="Rozliczenie fakturami.")
        self.assertEqual(titles(self.find("sklepow")), ["Sklepy"])
        self.assertEqual(titles(self.find("faktury")), ["Faktury"])

    def test_polish_accents_and_stroke_folded(self):
        self.note("Hasło", summary="Zażółć gęślą jaźń.")
        self.assertEqual(titles(self.find("zazolc")), ["Hasło"])
        self.assertEqual(titles(self.find("ZAŻÓŁĆ")), ["Hasło"])

    def test_polish_search_snippet_keeps_accents(self):
        self.note("Hasło", summary="Zażółć gęślą jaźń.")
        self.assertIn("Zażółć", self.find("zazolc").hits[0].line)

    def test_title_outranks_body(self):
        for i in range(6):
            self.note("Filler %d" % i, summary="unrelated words here")
        self.note("Mention", summary="we talk about tokens in passing", day="2026-06-02")
        self.note("Tokens", summary="short", day="2026-06-01")
        self.assertEqual(titles(self.find("tokens"))[0], "Tokens")

    def test_strict_before_loose(self):
        for i in range(4):
            self.note("Filler %d" % i, summary="unrelated")
        self.note("Loose", summary="sklepach everywhere", day="2026-06-05")
        self.note("Strict", summary="the sklepow approach", day="2026-06-01")
        rep = self.find("sklepow")
        self.assertEqual(rep.backend, "fts")
        self.assertEqual(titles(rep)[:2], ["Strict", "Loose"])

    def test_loose_only_flag_and_score_order(self):
        self.note("Alpha", summary="faktura here")
        rep = self.find("faktury")
        self.assertTrue(rep.loose_only)
        self.assertLess(rep.hits[0].score, 0)

    def test_filters_alone_and_combined(self):
        self.note("A", vendors=["OpenAI"], tags=["Cost"], summary="shared word", day="2026-01-05")
        self.note("B", vendors=["Anthropic"], models=["Claude"], tools=["Cursor"],
                  topics=["costs-and-invoices"], summary="shared word", day="2026-03-05",
                  baseline="confirms")
        self.note("C", vendors=["openai"], summary="shared word", day="2026-05-05", kind="video")
        self.assertEqual(sorted(titles(self.find("shared", vendor="OpenAI"))), ["A", "C"])
        self.assertEqual(titles(self.find("shared", model="claude")), ["B"])
        self.assertEqual(titles(self.find("shared", tool="Cursor")), ["B"])
        self.assertEqual(titles(self.find("shared", tag="cost")), ["A"])
        self.assertEqual(titles(self.find("shared", topic="costs-and-invoices")), ["B"])
        self.assertEqual(titles(self.find("shared", kind="video")), ["C"])
        self.assertEqual(titles(self.find("shared", baseline="confirms")), ["B"])
        self.assertEqual(titles(self.find("shared", vendor="OpenAI", kind="video")), ["C"])

    def test_since_filter(self):
        self.note("Old", summary="word", day="2026-01-05")
        self.note("New", summary="word", day="2026-06-05")
        self.assertEqual(titles(self.find("word", since="2026-03-01")), ["New"])

    def test_filters_agree_between_index_and_scan(self):
        self.note("A", vendors=["OpenAI"], summary="shared word", day="2026-01-05")
        self.note("B", vendors=["Other"], summary="shared word", day="2026-03-05")
        a = self.find("shared", vendor="openai", since="2026-01-01")
        with mock.patch.dict(os.environ, {"MAGPIE_FORCE_SCAN": "1"}):
            b = self.find("shared", vendor="openai", since="2026-01-01")
        self.assertEqual((a.backend, b.backend), ("fts", "scan"))
        self.assertEqual([h.path for h in a.hits], [h.path for h in b.hits])

    def test_hostile_queries_never_raise(self):
        self.note("A", summary="plain")
        for q in ['" OR NEAR( * -x:', 'a" AND "b', "title:foo", "(((", "NOT", "*", "\\", "''", "a*b"]:
            rep = self.find(q)
            self.assertIn(rep.backend, ("fts", "scan"))

    def test_marker_blocks_and_front_matter_not_searchable(self):
        self.note("A", summary="plain", vendors=["Zebracorp"])
        from magpie import kb_index
        kb_index.rebuild(self.kb)
        self.assertEqual(titles(self.find("Related")), [])
        self.assertEqual(titles(self.find("ingested")), [])
        self.assertEqual(titles(self.find("zebracorp")), ["A"])  # facts are searchable names

    def test_delete_index_gives_same_results(self):
        self.note("A", summary="plain word")
        first = [h.path for h in self.find("word").hits]
        for p in Path(self.index_dir).iterdir():
            p.unlink()
        self.assertEqual([h.path for h in self.find("word").hits], first)

    def test_edit_note_is_seen(self):
        p = Path(self.note("A", summary="plain"))
        self.assertEqual(titles(self.find("pineapple")), [])
        p.write_text(p.read_text(encoding="utf-8") + "\nA pineapple appears.\n", encoding="utf-8")
        self.assertEqual(titles(self.find("pineapple")), ["A"])

    def test_delete_note_removes_rows(self):
        p = Path(self.note("A", summary="plain"))
        self.find("plain")
        p.unlink()
        self.assertEqual(titles(self.find("plain")), [])
        conn = kb_db.open_index(self.kb)
        self.assertEqual(conn.execute("SELECT count(*) FROM notes").fetchone()[0], 0)
        self.assertEqual(conn.execute("SELECT count(*) FROM note_facts").fetchone()[0], 0)
        conn.close()

    def test_schema_bump_rebuilds(self):
        self.note("A", summary="plain")
        self.find("plain")
        path = kb_db.index_path(self.kb)
        c = sqlite3.connect(str(path))
        c.execute("PRAGMA user_version = 99")
        c.close()
        self.assertEqual(titles(self.find("plain")), ["A"])
        c = sqlite3.connect(str(path))
        self.assertEqual(c.execute("PRAGMA user_version").fetchone()[0], kb_db.SCHEMA_VERSION)
        c.close()

    def test_index_keyed_by_the_old_link_rule_is_rebuilt(self):
        # A row written under version 1 kept a source_key with its tracking tags; the
        # bump replaces it, so it matches a clean link to the same page again.
        self.note("A", summary="plain")
        self.find("plain")
        path = kb_db.index_path(self.kb)
        c = sqlite3.connect(str(path))
        c.execute("UPDATE notes SET source_key = 'stale'")
        c.execute("PRAGMA user_version = 1")
        c.close()
        self.assertEqual(titles(self.find("plain")), ["A"])
        c = sqlite3.connect(str(path))
        self.assertEqual(c.execute("PRAGMA user_version").fetchone()[0], kb_db.SCHEMA_VERSION)
        self.assertNotIn("stale", [r[0] for r in c.execute("SELECT source_key FROM notes")])
        c.close()

    def test_index_without_the_channel_columns_is_rebuilt(self):
        # Main's version 2 had no channel or duration_seconds columns; an index left at that
        # version must be replaced, not read with columns it does not have.
        self.note("A", summary="plain")
        self.find("plain")
        path = kb_db.index_path(self.kb)
        c = sqlite3.connect(str(path))
        c.execute("ALTER TABLE notes DROP COLUMN channel")
        c.execute("ALTER TABLE notes DROP COLUMN duration_seconds")
        c.execute("PRAGMA user_version = 2")
        c.close()
        report = self.find("plain")
        self.assertEqual(report.backend, "fts")
        self.assertEqual(titles(report), ["A"])
        c = sqlite3.connect(str(path))
        cols = [r[1] for r in c.execute("PRAGMA table_info(notes)")]
        c.close()
        self.assertIn("channel", cols)
        self.assertIn("duration_seconds", cols)

    def test_garbage_file_rebuilds(self):
        self.note("A", summary="plain")
        path = kb_db.index_path(self.kb)
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(b"this is not a database at all" * 50)
        rep = self.find("plain")
        self.assertEqual((rep.backend, titles(rep)), ("fts", ["A"]))

    def test_forced_scan(self):
        self.note("A", summary="plain")
        with mock.patch.dict(os.environ, {"MAGPIE_FORCE_SCAN": "1"}):
            rep = self.find("plain")
        self.assertEqual((rep.backend, titles(rep)), ("scan", ["A"]))
        self.assertIsNone(rep.hits[0].score)

    def test_scan_ignores_the_related_block(self):
        # A's related block names B's title; the plain scan must not count it as A's text.
        from magpie import kb_index
        self.note("Alpha piece", summary="first", vendors=("Acme",))
        self.note("Zebrafish report", summary="second", vendors=("Acme",))
        kb_index.rebuild(self.kb)
        with mock.patch.dict(os.environ, {"MAGPIE_FORCE_SCAN": "1"}):
            kb_index.rebuild(self.kb)  # forced scan: the blocks already written stay
            rep = self.find("zebrafish")
        self.assertEqual((rep.backend, titles(rep)), ("scan", ["Zebrafish report"]))

    def test_missing_fts5_falls_back(self):
        self.note("A", summary="plain")
        with mock.patch.object(kb_db, "has_fts5", return_value=False):
            rep = self.find("plain")
        self.assertEqual((rep.backend, titles(rep)), ("scan", ["A"]))

    def test_locked_index_falls_back(self):
        self.note("A", summary="plain")
        self.find("plain")  # build
        self.note("B", summary="plain too")
        holder = sqlite3.connect(str(kb_db.index_path(self.kb)), isolation_level=None)
        holder.execute("BEGIN IMMEDIATE")
        try:
            with mock.patch.object(kb_db, "BUSY_TIMEOUT", 0.1):
                rep = self.find("plain")
        finally:
            holder.execute("ROLLBACK")
            holder.close()
        self.assertEqual(rep.backend, "scan")
        self.assertEqual(sorted(titles(rep)), ["A", "B"])

    def test_side_files_chunked_and_baseline_indexed(self):
        p = Path(self.note("A", summary="plain"))
        side = p.with_name(p.stem + ".transcript.md")
        side.write_text("# Transcript: A\n\n[Back to the note](%s)\n\n[00:10] hello\n\n[01:00] bye\n" % p.name,
                        encoding="utf-8")
        Path(self.kb, "baseline.md").write_text("# Where we are today\n\nWe run on Zephyr servers.\n",
                                                encoding="utf-8")
        rep = self.find("zephyr")
        self.assertEqual(titles(rep), ["baseline"])
        self.assertEqual(rep.hits[0].kind, "baseline")
        conn = kb_db.open_index(self.kb)
        kb_db.refresh(self.kb, conn)
        self.assertEqual(conn.execute("SELECT count(*) FROM chunks").fetchone()[0], 1)
        self.assertEqual(conn.execute("SELECT label FROM chunks").fetchone()[0], "00:10")
        conn.close()

    def test_rebuild_all_matches_incremental(self):
        self.note("A", summary="plain", vendors=["X"])
        conn = kb_db.open_index(self.kb)
        r1 = kb_db.refresh(self.kb, conn)
        r2 = kb_db.rebuild_all(self.kb, conn)
        conn.close()
        self.assertEqual((r2.mode, r2.notes), ("full", r1.notes))

    def test_index_is_outside_the_knowledge_base(self):
        self.note("A", summary="plain")
        self.find("plain")
        names = [n for _, _, fs in os.walk(self.kb) for n in fs]
        self.assertFalse([n for n in names if ".sqlite" in n])

    def test_source_key_variants(self):
        k = kb_db.source_key
        self.assertEqual(k("HTTPS://www.Example.com/a/#frag"), k("http://example.com/a"))

    def test_source_key_ignores_secret_and_tracking_parameters(self):
        k = kb_db.source_key
        self.assertEqual(k("https://e.example/a?token=x&p=1"), k("https://e.example/a?p=1"))
        self.assertEqual(k("https://e.example/a?utm_source=n"), k("https://e.example/a"))
        self.assertEqual(k("https://e.example/f?X-Amz-Signature=s&id=2"), k("https://e.example/f?id=2"))


class ThousandNotesTest(IndexCase):
    def test_a_search_answers_in_under_half_a_second(self):
        folder = Path(self.kb, "notes")
        for i in range(1000):
            (folder / ("2026-01-%02d-note-%04d.md" % (i % 28 + 1, i))).write_text(
                "---\ntitle: \"Note %d about topic%d\"\nsource: \"https://e.com/%d\"\nkind: article\n"
                "ingested: 2026-01-%02d\ntopics: [automation]\nsummary: \"Summary %d\"\n"
                "vendors: [\"Vendor%d\"]\n---\n\n# Note %d\n\nBody text about invoices and models %d.\n"
                % (i, i % 50, i, i % 28 + 1, i, i % 40, i, i), encoding="utf-8")
        search.find(self.kb, ["invoices"], {}, 20)  # first build
        started = time.time()
        rep = search.find(self.kb, ["invoices", "topic7"], {}, 20)
        elapsed = time.time() - started
        self.assertEqual(rep.backend, "fts")
        self.assertTrue(rep.hits)
        self.assertLess(elapsed, 0.5)


if __name__ == "__main__":
    unittest.main()
