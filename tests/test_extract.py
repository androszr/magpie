import json
import unittest
from pathlib import Path

from magpie import extract
from magpie.extract import ExtractError
from magpie.tools import TimeoutExpired

from tests.fakes import FakeRunner, completed

FIX = Path(__file__).parent / "fixtures" / "articles"
URL = "https://news.example/a"
LONG = ("Open-source models cut the retail invoice. " * 10).strip()


def read(name):
    raw = (FIX / name).read_bytes()
    return raw.decode("latin-1" if name == "latin1.html" else "utf-8")


def tool_json(**kw):
    d = {"text": LONG, "title": "Tool title", "author": "Tool Author", "date": "2025-12-01",
         "sitename": "Tool Site"}
    d.update(kw)
    return completed(json.dumps(d))


class ToolTests(unittest.TestCase):
    def test_tool_output_is_used(self):
        runner = FakeRunner(tool_json())
        e = extract.extract(read("simple.html"), URL, tool_path="/x/trafilatura", run=runner)
        self.assertEqual((e.extractor, e.text, e.title, e.author, e.published, e.site, e.warnings),
                         ("trafilatura", LONG, "Tool title", "Tool Author", "2025-12-01", "Tool Site", []))
        self.assertEqual(runner.calls[0]["argv"], ["/x/trafilatura", "--json", "--with-metadata"])
        self.assertIn("<article>", runner.calls[0]["input"])

    def test_tool_without_metadata_falls_back_to_page_metadata(self):
        runner = FakeRunner(tool_json(title=None, author=None, date=None, sitename=None))
        e = extract.extract(read("simple.html"), URL, tool_path="/x/t", run=runner)
        self.assertEqual((e.title, e.author, e.published, e.site),
                         ("Open models for retail", "Ann Writer", "2026-03-04", "Example Daily"))

    def test_missing_tool(self):
        e = extract.extract(read("simple.html"), URL, tool_path=None)
        self.assertEqual((e.extractor, e.warnings), ("fallback", ["extractor_missing"]))

    def test_tool_lookup_default_uses_find_tool(self):
        from unittest import mock
        with mock.patch("magpie.extract.toolpath.find_tool", return_value=None) as ft:
            extract.extract(read("simple.html"), URL)
        ft.assert_called_once_with("trafilatura")

    def test_failing_tool_variants(self):
        cases = {"nonzero": completed("", returncode=1), "bad json": completed("not json"),
                 "not an object": completed("[1]"), "timeout": TimeoutExpired("t", 60),
                 "oserror": OSError("gone"), "empty text": tool_json(text=""),
                 "short text": tool_json(text="too short")}
        for name, resp in cases.items():
            with self.subTest(name):
                e = extract.extract(read("simple.html"), URL, tool_path="/x/t", run=FakeRunner(resp))
                self.assertEqual((e.extractor, e.warnings), ("fallback", ["extractor_failed"]))


class FallbackTests(unittest.TestCase):
    def test_noisy_page_keeps_article_drops_chrome(self):
        e = extract.extract(read("noisy.html"), URL, tool_path=None)
        self.assertIn("Retail teams are moving routine work", e.text)
        self.assertIn("The real article", e.text)
        for junk in ("NAV_TEXT", "FOOTER_TEXT", "HEADER_TEXT", "ASIDE_TEXT", "SCRIPT_TEXT",
                     "STYLE_TEXT", "cookies"):
            self.assertNotIn(junk, e.text)

    def test_paragraphs_kept(self):
        e = extract.extract(read("noisy.html"), URL, tool_path=None)
        self.assertGreaterEqual(e.text.count("\n\n"), 3)

    def test_entities_unescaped(self):
        html = "<article><p>Fish &amp; chips &eacute;t&eacute; " + "x " * 150 + "</p></article>"
        self.assertIn("Fish & chips été", extract.extract(html, URL, tool_path=None).text)

    def test_latin1_accents_survive(self):
        e = extract.extract(read("latin1.html"), URL, tool_path=None)
        self.assertIn("café déjà préparé", e.text)
        self.assertEqual(e.title, "Café été")

    def test_empty_shell_is_no_text(self):
        with self.assertRaises(ExtractError) as c:
            extract.extract(read("empty.html"), URL, tool_path=None)
        self.assertEqual(c.exception.reason, "no_text")

    def test_short_text_is_no_text(self):
        with self.assertRaises(ExtractError):
            extract.extract("<p>tiny</p>", URL, tool_path=None)

    def test_body_text_used_when_no_article_or_main(self):
        html = "<html><body><div>" + "Plain body words here. " * 20 + "</div></body></html>"
        self.assertIn("Plain body words", extract.extract(html, URL, tool_path=None).text)


class MetadataTests(unittest.TestCase):
    def meta(self, html):
        html = html + "<article>" + "Body words for length. " * 20 + "</article>"
        return extract.extract(html, URL, tool_path=None)

    def test_simple_fixture(self):
        e = extract.extract(read("simple.html"), URL, tool_path=None)
        self.assertEqual((e.title, e.author, e.published, e.site),
                         ("Open models for retail", "Ann Writer", "2026-03-04", "Example Daily"))

    def test_title_falls_back_to_title_tag_with_site_suffix_trimmed(self):
        e = self.meta("<title>Hello world | Daily Planet</title><meta property='og:site_name' content='Daily Planet'>")
        self.assertEqual(e.title, "Hello world")

    def test_title_from_h1_and_host_as_site(self):
        e = self.meta("<h1>Just a heading</h1>")
        self.assertEqual((e.title, e.site), ("Just a heading", "news.example"))

    def test_jsonld_author_and_date(self):
        ld = json.dumps({"@type": "Article", "author": {"name": "Jo Json"}, "datePublished": "2024-05-06T01:02:03+02:00"})
        e = self.meta('<script type="application/ld+json">%s</script>' % ld)
        self.assertEqual((e.author, e.published), ("Jo Json", "2024-05-06"))

    def test_broken_jsonld_is_ignored(self):
        e = self.meta('<script type="application/ld+json">{nope</script>')
        self.assertIsNone(e.author)

    def test_time_element_date(self):
        self.assertEqual(self.meta('<time datetime="2023-01-02">x</time>').published, "2023-01-02")

    def test_meta_name_date_and_rfc2822(self):
        self.assertEqual(self.meta('<meta name="date" content="Tue, 05 Mar 2024 10:00:00 GMT">').published, "2024-03-05")

    def test_unparseable_date_is_omitted(self):
        self.assertIsNone(self.meta('<meta name="date" content="last tuesday">').published)
        self.assertIsNone(self.meta('<meta name="date" content="2024-13-45">').published)


if __name__ == "__main__":
    unittest.main()
