import json
import os
import re
import tempfile
import unittest
from datetime import date
from pathlib import Path
from unittest import mock

from magpie import kb, kb_index
from magpie.topics import TOPICS, TOPIC_SLUGS


def put(kb_dir, name, text):
    p = Path(kb_dir) / "notes" / name
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(text, encoding="utf-8")
    return p


def file_note(kb_dir, title, day, topics, summary="A summary."):
    return kb.write_note(kb_dir, kb.Note(
        title=title, source="https://example.com/x", kind="article", ingested=day,
        topics=topics, summary=summary, why_it_matters="W.", key_points=["k"],
        source_details=["d"]))


class ReadNoteTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.dir = self.tmp.name

    def test_flow_list_and_quoted_scalars(self):
        p = put(self.dir, "2026-01-02-a.md",
                '---\ntitle: "A \\"q\\" title"\nsource: \'s\'\nkind: article\n'
                'ingested: "2026-01-02"\ntopics: ["automation", \'costs-and-invoices\']\n---\n'
                "# x\n\n## Summary\n\nHello.\n")
        m = kb_index.read_note(p)
        self.assertEqual(m.title, 'A "q" title')
        self.assertEqual(m.source, "s")
        self.assertEqual(m.topics, ["automation", "costs-and-invoices"])
        self.assertEqual(m.summary, "Hello.")

    def test_block_list(self):
        p = put(self.dir, "2026-01-02-a.md",
                "---\ntitle: T\ntopics:\n  - automation\n  - skills-business\n---\nbody\n")
        self.assertEqual(kb_index.read_note(p).topics, ["automation", "skills-business"])

    def test_missing_front_matter_defaults_from_filename(self):
        p = put(self.dir, "2026-03-04-some-old-note.md", "just text\n")
        m = kb_index.read_note(p)
        self.assertEqual((m.title, m.ingested, m.topics, m.kind, m.source),
                         ("some old note", "2026-03-04", [], "", ""))

    def test_unknown_topic_dropped_with_warning(self):
        p = put(self.dir, "2026-01-02-a.md", "---\ntitle: T\ntopics: [gossip, automation]\n---\n")
        m = kb_index.read_note(p)
        self.assertEqual(m.topics, ["automation"])
        self.assertEqual(m.warnings, ["unknown_topic:gossip"])

    def test_summary_sources(self):
        a = put(self.dir, "2026-01-02-a.md", "---\ntitle: T\nsummary: From front.\n---\n## Summary\n\nBody.\n")
        self.assertEqual(kb_index.read_note(a).summary, "From front.")
        long = "word " * 80
        b = put(self.dir, "2026-01-02-b.md", "---\ntitle: T\n---\n## Summary\n\n%s\n" % long)
        s = kb_index.read_note(b).summary
        self.assertLessEqual(len(s), 201)
        self.assertTrue(s.endswith("…"))
        self.assertNotIn("word…", s.replace("word word", ""))  # cut on a word boundary

    def test_ordering_newest_first_with_tiebreak(self):
        put(self.dir, "2026-01-01-a.md", "---\ntitle: A\n---\n")
        put(self.dir, "2026-02-01-b.md", "---\ntitle: B\n---\n")
        put(self.dir, "2026-02-01-c.md", "---\ntitle: C\n---\n")
        names = [n.rel_path for n in kb_index.list_notes(self.dir)]
        self.assertEqual(names, ["notes/2026-02-01-c.md", "notes/2026-02-01-b.md",
                                 "notes/2026-01-01-a.md"])


class DurationAndChannelTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.dir = self.tmp.name

    def read(self, front):
        p = put(self.dir, "2026-01-02-a.md", "---\ntitle: T\n%s---\nbody\n" % front)
        return kb_index.read_note(p)

    def test_read_note_duration_seconds_wins(self):
        m = self.read('channel: "Some Channel"\nduration: "17:31"\nduration_seconds: 1500\n')
        self.assertEqual((m.channel, m.duration_seconds), ("Some Channel", 1500))

    def test_read_note_parses_duration_text(self):
        self.assertEqual(self.read('duration: "17:31"\n').duration_seconds, 1051)
        self.assertEqual(self.read('duration: "1:02:12"\n').duration_seconds, 3732)
        self.assertEqual(self.read('duration: "99:99"\n').duration_seconds, 0)

    def test_read_note_unknown_duration_and_channel_are_empty(self):
        m = self.read('channel: "Unknown"\nduration: "unknown"\n')
        self.assertEqual((m.channel, m.duration_seconds), ("", 0))

    def test_read_note_without_keys_defaults(self):
        m = self.read("")
        self.assertEqual((m.channel, m.duration_seconds), ("", 0))


class SpliceTests(unittest.TestCase):
    def test_fresh_page_gets_title(self):
        out = kb_index.splice_block(None, "BODY", "generated", "Title")
        self.assertTrue(out.startswith("# Title\n\n<!-- magpie:generated:start"))
        self.assertTrue(out.endswith("<!-- magpie:generated:end -->\n"))

    def test_text_above_and_below_kept_byte_for_byte(self):
        first = kb_index.splice_block(None, "ONE", "generated", "T")
        mine = "MY TOP  \n\n" + first + "\n  my tail, no newline"
        out = kb_index.splice_block(mine, "TWO", "generated", "T")
        self.assertTrue(out.startswith("MY TOP  \n\n# T"))
        self.assertTrue(out.endswith("\n  my tail, no newline"))
        self.assertIn("TWO", out)
        self.assertNotIn("ONE", out)

    def test_page_without_markers_gets_block_appended(self):
        out = kb_index.splice_block("hand written", "B", "generated", "T")
        self.assertTrue(out.startswith("hand written\n\n<!-- magpie:generated:start"))

    def test_broken_markers_return_none(self):
        start = "<!-- magpie:generated:start -->\n"
        end = "<!-- magpie:generated:end -->\n"
        for text in (start + "x\n", end + "x\n", end + start, start + end + start + end):
            self.assertIsNone(kb_index.splice_block(text, "B", "generated", "T"))


class RebuildTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.dir = self.tmp.name

    def read(self, rel):
        return (Path(self.dir) / rel).read_text(encoding="utf-8")

    def test_empty_kb_gets_index_and_five_topic_pages(self):
        r = kb_index.rebuild(self.dir)
        self.assertEqual(r.notes, 0)
        self.assertIn("_No notes yet._", self.read("index.md"))
        for slug in TOPIC_SLUGS:
            self.assertIn("_No notes yet._", self.read("topics/%s.md" % slug))
        self.assertEqual(len(list((Path(self.dir) / "topics").glob("*.md"))), 5)

    def test_not_yet_written_then_a_link(self):
        kb_index.rebuild(self.dir)
        text = self.read("index.md")
        self.assertIn("*not yet written*", text)
        self.assertNotIn("](baseline.md)", text)
        (Path(self.dir) / "baseline.md").write_text("# base\n")
        kb_index.rebuild(self.dir)
        text = self.read("index.md")
        self.assertIn("[Where we are today](baseline.md)", text)
        self.assertNotIn("not yet written", text)

    def test_index_lists_where_first(self):
        kb_index.rebuild(self.dir)
        text = self.read("index.md")
        self.assertLess(text.index("Where we are today"), text.index("## Topics"))
        self.assertLess(text.index("## Topics"), text.index("## Latest notes"))

    def test_index_caps_at_twenty(self):
        for i in range(25):
            put(self.dir, "2026-01-%02d-n%d.md" % (i + 1, i), "---\ntitle: N%d\n---\n" % i)
        kb_index.rebuild(self.dir)
        latest = self.read("index.md").split("## Latest notes")[1]
        self.assertEqual(latest.count("- 2026-"), 20)
        self.assertIn("N24", latest)
        self.assertNotIn("N0]", latest)

    def test_topic_page_lists_exactly_its_notes_with_summary(self):
        file_note(self.dir, "Cheap models", date(2026, 5, 1), ["costs-and-invoices"], "Costs less.")
        file_note(self.dir, "Auto thing", date(2026, 5, 2), ["automation"])
        kb_index.rebuild(self.dir)
        costs = self.read("topics/costs-and-invoices.md")
        self.assertIn("Cheap models", costs)
        self.assertIn("Costs less.", costs)
        self.assertNotIn("Auto thing", costs)
        self.assertIn("[Back to the index](../index.md)", costs)
        self.assertIn("1 note", costs)

    def test_second_rebuild_changes_nothing(self):
        file_note(self.dir, "One", date(2026, 5, 1), ["automation"])
        file_note(self.dir, "Two", date(2026, 5, 2), ["automation", "skills-business"])
        kb_index.rebuild(self.dir)
        files = [p for p in Path(self.dir).rglob("*.md")]
        before = {p: (p.read_bytes(), p.stat().st_mtime_ns) for p in files}
        r = kb_index.rebuild(self.dir)
        self.assertEqual(r.changed, [])
        self.assertEqual({p: (p.read_bytes(), p.stat().st_mtime_ns) for p in files}, before)

    def test_note_has_exactly_one_topics_block(self):
        p = file_note(self.dir, "One", date(2026, 5, 1), ["automation"])
        kb_index.rebuild(self.dir)
        kb_index.rebuild(self.dir)
        text = p.read_text(encoding="utf-8")
        self.assertEqual(text.count("<!-- magpie:topics:start"), 1)
        self.assertEqual(text.count("[Automation](../topics/automation.md)"), 1)

    def test_front_matter_topic_change_propagates_and_legacy_line_is_replaced(self):
        p = put(self.dir, "2026-01-01-old.md",
                '---\ntitle: "Old"\ntopics: ["automation"]\n---\n\n# Old\n\n'
                "**Topics:** [Automation](../topics/automation.md)\n\n## Summary\n\nS.\n")
        kb_index.rebuild(self.dir)
        text = p.read_text(encoding="utf-8")
        self.assertNotIn("**Topics:**", text)
        self.assertEqual(text.count("../topics/automation.md"), 1)
        text = text.replace('["automation"]', '["skills-business"]')
        p.write_text(text, encoding="utf-8")
        kb_index.rebuild(self.dir)
        after = p.read_text(encoding="utf-8")
        self.assertIn("../topics/skills-business.md", after)
        self.assertNotIn("../topics/automation.md", after)
        self.assertIn("## Summary\n\nS.", after)

    def test_broken_markers_left_untouched_with_warning(self):
        kb_index.rebuild(self.dir)
        idx = Path(self.dir) / "index.md"
        idx.write_text("mine\n<!-- magpie:generated:start -->\nno end\n", encoding="utf-8")
        before = idx.read_bytes()
        r = kb_index.rebuild(self.dir)
        self.assertEqual(idx.read_bytes(), before)
        self.assertIn("markers_broken:index.md", r.warnings)

    def test_hand_written_text_survives_rebuild(self):
        kb_index.rebuild(self.dir)
        idx = Path(self.dir) / "index.md"
        idx.write_text("MY OWN LINE\n\n" + idx.read_text() + "\nMY TAIL LINE\n", encoding="utf-8")
        file_note(self.dir, "New", date(2026, 5, 1), ["automation"])
        kb_index.rebuild(self.dir)
        text = idx.read_text()
        self.assertTrue(text.startswith("MY OWN LINE\n"))
        self.assertTrue(text.endswith("\nMY TAIL LINE\n"))
        self.assertIn("New", text)

    def test_lock_held_elsewhere_times_out(self):
        import fcntl
        Path(self.dir).mkdir(exist_ok=True)
        fh = open(str(Path(self.dir) / kb_index.LOCK_NAME), "a")
        self.addCleanup(fh.close)
        fcntl.flock(fh.fileno(), fcntl.LOCK_EX)
        with mock.patch.object(kb_index, "LOCK_SECONDS", 0.2):
            with self.assertRaises(kb_index.KbLockTimeout):
                kb_index.rebuild(self.dir)

    def test_titles_with_brackets_and_spaces_stay_valid_links(self):
        file_note(self.dir, "A [b] c", date(2026, 5, 1), ["automation"])
        kb_index.rebuild(self.dir)
        self.assertIn("[A \\[b\\] c](notes/2026-05-01-a-b-c.md)", self.read("index.md"))


class KbLinksTest(unittest.TestCase):
    def test_every_relative_link_resolves(self):
        with tempfile.TemporaryDirectory() as d:
            file_note(d, "One", date(2026, 5, 1), ["automation", "costs-and-invoices"])
            file_note(d, "Two [x]", date(2026, 5, 2), ["skills-technical"])
            file_note(d, "Three", date(2026, 5, 3), [])
            kb_index.rebuild(d)
            pages = [Path(d) / "index.md"] + sorted((Path(d) / "topics").glob("*.md")) \
                + sorted((Path(d) / "notes").glob("*.md"))
            checked = 0
            for page in pages:
                for target in re.findall(r"(?<!\\)\]\(([^)#]+)\)", page.read_text(encoding="utf-8")):
                    if "://" in target:
                        continue
                    from urllib.parse import unquote
                    self.assertTrue((page.parent / unquote(target)).resolve().is_file(),
                                    "%s -> %s" % (page.name, target))
                    checked += 1
            self.assertGreater(checked, 15)

class PlantedMarkupTests(unittest.TestCase):
    def test_index_and_topic_pages_show_planted_markup_as_text_and_rebuild_is_stable(self):
        from tests.test_mdsafe import P, assert_inert
        with tempfile.TemporaryDirectory() as d:
            kb.write_note(d, kb.Note(title=P, source="https://example.com/a", kind="article",
                                     ingested=date(2026, 6, 1), topics=["automation"], summary=P,
                                     why_it_matters="W.", key_points=["k"], source_details=["d"]))
            put(d, "2026-06-02-hand.md",
                '---\ntitle: %s\nsummary: %s\nkind: "article"\ningested: "2026-06-02"\n'
                'topics: ["automation"]\n---\n\n# Hand\n' % (json.dumps(P), json.dumps(P)))
            kb_index.rebuild(d)
            index = Path(d, "index.md").read_text(encoding="utf-8")
            topic = Path(d, "topics", "automation.md").read_text(encoding="utf-8")
            assert_inert(self, index)
            assert_inert(self, topic)
            self.assertIn("(notes/2026-06-02-hand.md)", index)
            again = kb_index.rebuild(d)
            self.assertEqual(again.changed, [])
            self.assertEqual(Path(d, "index.md").read_text(encoding="utf-8"), index)
            self.assertEqual(Path(d, "topics", "automation.md").read_text(encoding="utf-8"), topic)

    def test_entity_names_are_plain_text_in_entity_pages_and_related_blocks(self):
        from tests.test_mdsafe import P, assert_inert
        with tempfile.TemporaryDirectory() as d:
            for n, day in (("One", date(2026, 6, 1)), ("Two", date(2026, 6, 2))):
                kb.write_note(d, kb.Note(title=n, source="https://example.com/" + n, kind="article",
                                         ingested=day, topics=["automation"], summary="S.",
                                         why_it_matters="W.", key_points=["k"], vendors=[P]))
            kb_index.rebuild(d)
            pages = [p for p in Path(d).rglob("*.md")]
            self.assertTrue(any(p.parent.name == "entities" for p in pages))
            for p in pages:
                assert_inert(self, p.read_text(encoding="utf-8"))
            before = {p: p.read_text(encoding="utf-8") for p in pages}
            self.assertEqual(kb_index.rebuild(d).changed, [])
            for p, text in before.items():
                self.assertEqual(p.read_text(encoding="utf-8"), text)


if __name__ == "__main__":
    unittest.main()


class TopicNameEscapeTests(unittest.TestCase):
    def test_note_topics_block_escapes_a_named_topic(self):
        from magpie import topics as topics_mod
        prof = topics_mod.added_profile("b1", "Odd", "About.", [
            topics_mod.Topic("c-plus", "C[++] <tips>", "d")])
        with topics_mod.using(prof):
            block = kb_index.render_note_topics_block(["c-plus"])
        self.assertIn("- [C\\[++\\] \\<tips\\>](../topics/c-plus.md)", block)


class RobustnessTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.dir = self.tmp.name

    def test_undecodable_page_left_alone_with_warning(self):
        kb_index.rebuild(self.dir)
        page = Path(self.dir) / "topics" / "automation.md"
        page.write_bytes(b"mine \xff\xfe bytes\n")
        r = kb_index.rebuild(self.dir)
        self.assertIn("unreadable:topics/automation.md", r.warnings)
        self.assertEqual(page.read_bytes(), b"mine \xff\xfe bytes\n")

    def test_undecodable_note_uses_defaults(self):
        put(self.dir, "2026-01-01-bad.md", "x")
        (Path(self.dir) / "notes" / "2026-01-01-bad.md").write_bytes(b"\xff\xfe\n")
        r = kb_index.rebuild(self.dir)
        self.assertIn("unreadable:notes/2026-01-01-bad.md", r.warnings)
        self.assertIn("bad", (Path(self.dir) / "index.md").read_text())

    def test_rewritten_page_keeps_mode(self):
        kb_index.rebuild(self.dir)
        idx = Path(self.dir) / "index.md"
        self.assertEqual(idx.stat().st_mode & 0o777, 0o644)
        idx.chmod(0o640)
        file_note(self.dir, "New", date(2026, 5, 1), [])
        kb_index.rebuild(self.dir)
        self.assertEqual(idx.stat().st_mode & 0o777, 0o640)

    def test_written_note_is_complete_and_0644(self):
        p = file_note(self.dir, "Whole", date(2026, 5, 1), ["automation"])
        self.assertEqual(p.stat().st_mode & 0o777, 0o644)
        self.assertIn("## Source details", p.read_text())
        self.assertEqual([x.name for x in p.parent.iterdir()], [p.name])

    def test_folder_without_hard_links_still_files_notes(self):
        with mock.patch.object(kb.os, "link", side_effect=PermissionError("no links")):
            a = file_note(self.dir, "Same", date(2026, 5, 1), ["automation"])
            b = file_note(self.dir, "Same", date(2026, 5, 1), ["automation"])
        self.assertEqual((a.name, b.name), ("2026-05-01-same.md", "2026-05-01-same-2.md"))
        self.assertIn("## Source details", b.read_text())
        self.assertEqual(sorted(x.name for x in a.parent.iterdir()), sorted([a.name, b.name]))
