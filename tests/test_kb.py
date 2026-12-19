import json
import tempfile
import unittest
from datetime import date
from pathlib import Path

from magpie import kb


def make_note(**kw):
    base = dict(title="Open models: a \"cheaper\" path", source="https://example.com/p",
                kind="article", ingested=date(2026, 12, 19),
                topics=["automation", "costs-and-invoices"], summary="S.",
                why_it_matters="W.", key_points=["one", "two"],
                source_details=["by someone"])
    base.update(kw)
    return kb.Note(**base)


def read_front_matter(text):
    lines = text.split("\n")
    assert lines[0] == "---"
    end = lines.index("---", 1)
    out = {}
    for line in lines[1:end]:
        k, v = line.split(": ", 1)
        out[k] = json.loads(v)
    return out


class SlugTests(unittest.TestCase):
    def test_cases(self):
        self.assertEqual(kb.slugify("Café Déjà Vu!"), "cafe-deja-vu")
        self.assertEqual(kb.slugify("  A -- B  "), "a-b")
        self.assertEqual(kb.slugify("🚀🚀"), "untitled")
        self.assertEqual(kb.slugify(""), "untitled")
        long = kb.slugify("word " * 60)
        self.assertLessEqual(len(long), 60)
        self.assertFalse(long.endswith("-"))
        self.assertEqual(kb.slugify("x" * 200), "x" * 60)


class RenderTests(unittest.TestCase):
    def test_front_matter_parses_back(self):
        text = kb.render_note(make_note())
        fm = read_front_matter(text)
        self.assertEqual(fm["title"], 'Open models: a "cheaper" path')
        self.assertEqual(fm["kind"], "article")
        self.assertEqual(fm["ingested"], "2026-12-19")
        self.assertIn('topics: ["automation", "costs-and-invoices"]', text)

    def test_source_with_token_renders_without_it(self):
        text = kb.render_note(make_note(source="https://e.example/a?access_token=x&p=1"))
        self.assertEqual(read_front_matter(text)["source"], "https://e.example/a?p=1")
        self.assertNotIn("access_token", text)

    def test_file_and_youtube_sources_render_unchanged(self):
        for src in ("file:///Users/x/film.mov", "https://www.youtube.com/watch?v=dQw4w9WgXcQ"):
            with self.subTest(src=src):
                self.assertEqual(read_front_matter(kb.render_note(make_note(source=src)))["source"], src)

    def test_sections_in_order_and_links(self):
        text = kb.render_note(make_note())
        idx = [text.index(h) for h in ("## Summary", "## Why it matters for our AI stack",
                                       "## Key points", "## Source details")]
        self.assertEqual(idx, sorted(idx))
        self.assertIn("[Automation](../topics/automation.md)", text)
        self.assertIn("- one\n- two", text)
        self.assertTrue(text.endswith("\n"))

    def test_bad_topic_and_kind_raise(self):
        with self.assertRaises(ValueError):
            make_note(topics=["gossip"])
        with self.assertRaises(ValueError):
            make_note(kind="podcast")

    def test_duplicate_topics_dropped(self):
        n = make_note(topics=["automation", "automation"])
        self.assertEqual(n.topics, ["automation"])


class WriteTests(unittest.TestCase):
    def test_write_note_into_temporary_knowledge_base(self):
        with tempfile.TemporaryDirectory() as d:
            p = kb.write_note(d, make_note())
            self.assertEqual(p.parent, Path(d) / "notes")
            self.assertEqual(p.name, "2026-12-19-open-models-a-cheaper-path.md")
            self.assertTrue((Path(d) / "topics").is_dir())
            self.assertIn("## Summary", p.read_text(encoding="utf-8"))

    def test_second_write_never_overwrites_the_first(self):
        with tempfile.TemporaryDirectory() as d:
            first = kb.write_note(d, make_note())
            before = first.read_bytes()
            second = kb.write_note(d, make_note(summary="different"))
            third = kb.write_note(d, make_note())
            self.assertEqual(second.name, first.stem + "-2.md")
            self.assertEqual(third.name, first.stem + "-3.md")
            self.assertEqual(first.read_bytes(), before)

    def test_ensure_layout_idempotent_and_no_index(self):
        with tempfile.TemporaryDirectory() as d:
            kb.ensure_layout(Path(d) / "kb")
            kb.ensure_layout(Path(d) / "kb")
            names = sorted(p.name for p in (Path(d) / "kb").iterdir())
            self.assertEqual(names, ["notes", "topics"])


class SidecarTests(unittest.TestCase):
    def write(self, **block):
        d = tempfile.mkdtemp()
        self.addCleanup(__import__("shutil").rmtree, d, True)
        p = kb.write_note(d, make_note(kind="video", video=kb.VideoBlock("01:00", **block)))
        side = p.with_name(p.stem + kb.TRANSCRIPT_SUFFIX)
        return p, side

    def test_transcript_and_slides_share_the_page(self):
        p, side = self.write(transcript="[00:01] hi", slides="[00:00] f_0001.jpg \u2014 Title: words")
        text = side.read_text(encoding="utf-8")
        self.assertIn("[00:01] hi\n\n## On screen\n\n[00:00] f_0001.jpg", text)
        self.assertIn("transcript: ", p.read_text(encoding="utf-8"))

    def test_slides_only_still_write_the_page_and_the_link(self):
        p, side = self.write(slides="[00:00] f_0001.jpg \u2014 Title: words")
        text = side.read_text(encoding="utf-8")
        self.assertIn("No spoken words were found.", text)
        self.assertIn("## On screen", text)
        self.assertIn("[full transcript](%s)" % side.name, p.read_text(encoding="utf-8"))

    def test_neither_writes_no_page(self):
        p, side = self.write()
        self.assertFalse(side.exists())
        self.assertNotIn("transcript:", p.read_text(encoding="utf-8"))


class RichNoteTests(unittest.TestCase):
    def test_rich_sections_render_in_order_between_key_points_and_source(self):
        from datetime import date
        note = kb.Note(title="T", source="https://x.example/a", kind="article",
                       ingested=date(2026, 12, 19), topics=["automation"], summary="S.",
                       why_it_matters="W.", key_points=["k"], source_details=["Link: x"],
                       sections=[("Part one", "Body one."), ("Part two", "Body two.")],
                       takeaways=["Try it"], caveats=["Vendor view"])
        text = kb.render_note(note, "stem")
        order = [text.index(h) for h in ("## Key points", "## In detail", "### Part one",
                                         "### Part two", "## What we could try", "## Caveats",
                                         "## Source details")]
        self.assertEqual(order, sorted(order))
        self.assertIn("- Try it", text)

    def test_plain_note_has_no_rich_headings(self):
        from datetime import date
        note = kb.Note(title="T", source="s", kind="article", ingested=date(2026, 12, 19),
                       topics=[], summary="S.", why_it_matters="W.", key_points=["k"])
        text = kb.render_note(note)
        for h in ("## In detail", "## What we could try", "## Caveats"):
            self.assertNotIn(h, text)

if __name__ == "__main__":
    unittest.main()
