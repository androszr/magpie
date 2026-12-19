import functools
import io
import json
import os
import tempfile
import unittest
from datetime import date
from pathlib import Path
from unittest import mock

from magpie import article, cli, extract, fetch, ingest
from magpie.claude import ClaudeError
from magpie.fetch import FetchError, Page

from tests.fakes import FakeClaude
from tests.test_mdsafe import P, assert_inert

FIX = Path(__file__).parent / "fixtures" / "articles"
URL = "https://news.example/open-models"
GOOD = json.dumps({"title": "Open models for retail", "summary": "Retail moves to open models.",
                   "why_it_matters": "Predictable invoices for our stack.",
                   "key_points": ["costs fall", "skills needed", "migrate slowly"],
                   "topics": ["models-and-open-source-migration", "costs-and-invoices"]})


def run(*argv):
    out, err = io.StringIO(), io.StringIO()
    code = cli.main(list(argv), out, err)
    return code, out.getvalue(), err.getvalue()


def lines(text):
    return [json.loads(l) for l in text.splitlines()]


def page_of(name, url=URL):
    return Page(url, 200, "text/html", "utf-8", (FIX / name).read_text(encoding="utf-8"))


class Fetcher:
    def __init__(self, result):
        self.result, self.calls = result, []

    def __call__(self, url):
        self.calls.append(url)
        if isinstance(self.result, BaseException):
            raise self.result
        return self.result


def no_tool_extract(html, url):
    return extract.extract(html, url, tool_path=None)


class Base(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.mkdtemp()
        self.home = os.path.join(self.dir, "home")
        os.makedirs(self.home)
        self.kb = os.path.join(self.dir, "kb")
        self.log = os.path.join(self.dir, "events.jsonl")
        p = mock.patch.dict(os.environ, {
            "HOME": self.home, "MAGPIE_SETTINGS": os.path.join(self.dir, "settings.json"),
            "MAGPIE_ANALYTICS_LOG": self.log})
        p.start()
        self.addCleanup(p.stop)
        saved = dict(ingest.INGESTERS)
        self.addCleanup(lambda: (ingest.INGESTERS.clear(), ingest.INGESTERS.update(saved)))

    def wire(self, fetcher, claude, extractor=no_tool_extract):
        ingest.register("article", functools.partial(
            article.ingest_article, fetcher=fetcher, extractor=extractor, claude=claude,
            today=date(2026, 12, 19)))

    def notes(self):
        d = Path(self.kb) / "notes"
        return sorted(f for f in d.glob("*.md") if not f.name.endswith(".source.md")) if d.exists() else []

    def events(self):
        if not os.path.exists(self.log):
            return []
        return [json.loads(l) for l in Path(self.log).read_text(encoding="utf-8").splitlines()]

    def assertHomeUntouched(self):
        self.assertEqual(os.listdir(self.home), [])


class EndToEndTests(Base):
    def test_note_is_filed_with_stages_in_order(self):
        claude = FakeClaude(GOOD)
        self.wire(Fetcher(page_of("simple.html")), claude)
        code, out, _ = run("ingest", URL, "--kb", self.kb, "--json")
        self.assertEqual(code, 0)
        out_lines = lines(out)
        stages = [l["stage"] for l in out_lines if l["event"] == "progress"]
        self.assertEqual([s for i, s in enumerate(stages) if i == 0 or s != stages[i - 1]],
                         ["queued", "fetching", "extracting", "understanding", "filing", "done"])
        result = out_lines[-1]
        self.assertEqual((result["event"], result["status"], result["kind"], result["error"]),
                         ("result", "ok", "article", None))
        self.assertTrue(os.path.exists(result["note_path"]))
        files = self.notes()
        self.assertEqual([str(f) for f in files], [result["note_path"]])
        text = files[0].read_text(encoding="utf-8")
        for needle in ('title: "Open models for retail"', 'source: "%s"' % URL, 'kind: "article"',
                       'ingested: "2026-12-19"', 'topics: ["models-and-open-source-migration", "costs-and-invoices"]',
                       "## Summary", "## Why it matters for our AI stack", "## Key points",
                       "## Source details", "- costs fall", "Extractor: fallback", "Author: Ann Writer",
                       "Published: 2026-03-04", "Site: Example Daily", "Read all "):
            self.assertIn(needle, text)
        self.assertHomeUntouched()

    def test_human_mode_prints_path_only_on_stdout(self):
        self.wire(Fetcher(page_of("simple.html")), FakeClaude(GOOD))
        code, out, err = run("ingest", URL, "--kb", self.kb)
        self.assertEqual(code, 0)
        self.assertEqual(out.strip(), str(self.notes()[0]))
        self.assertIn("[fetching]", err)

    def test_fragment_removed_from_source(self):
        self.wire(Fetcher(page_of("simple.html", URL + "#section")), FakeClaude(GOOD))
        run("ingest", URL, "--kb", self.kb)
        self.assertIn('source: "%s"\n' % URL, self.notes()[0].read_text(encoding="utf-8"))

    def test_token_stripped_from_source_and_details_but_fetch_uses_original(self):
        full = URL + "?token=s3cr3t&id=7&utm_source=x"
        fetcher = Fetcher(page_of("simple.html", full))
        self.wire(fetcher, FakeClaude(GOOD))
        run("ingest", full, "--kb", self.kb)
        self.assertEqual(fetcher.calls, [full])
        text = self.notes()[0].read_text(encoding="utf-8")
        self.assertIn('source: "%s?id=7"' % URL, text)
        self.assertIn("Link: %s?id=7" % URL, text)
        self.assertNotIn("s3cr3t", text)
        self.assertNotIn("utm_source", text)
        self.assertNotIn("Requested link:", text)

    def test_presigned_redirect_target_is_scrubbed(self):
        signed = "https://files.example/f.html?X-Amz-Signature=SIGVAL&X-Amz-Credential=CREDVAL&id=3"
        self.wire(Fetcher(page_of("simple.html", signed)), FakeClaude(GOOD))
        run("ingest", URL, "--kb", self.kb)
        for f in Path(self.kb, "notes").glob("*.md"):
            text = f.read_text(encoding="utf-8")
            self.assertNotIn("SIGVAL", text)
            self.assertNotIn("CREDVAL", text)
        text = self.notes()[0].read_text(encoding="utf-8")
        self.assertIn("Link: https://files.example/f.html?id=3", text)
        self.assertIn("Requested link: %s" % URL, text)

    def test_link_cleaned_event_counts_only(self):
        full = URL + "?token=s3cr3t&utm_source=x"
        self.wire(Fetcher(page_of("simple.html", full)), FakeClaude(GOOD))
        run("ingest", full, "--kb", self.kb)
        ev = [e for e in self.events() if e["event"] == "link_cleaned"]
        self.assertEqual(len(ev), 1)
        self.assertEqual({k: v for k, v in ev[0].items() if k in ("kind", "secrets_removed", "tracking_removed")},
                         {"kind": "article", "secrets_removed": 1, "tracking_removed": 1})
        self.assertNotIn("news.example", json.dumps(ev[0]))

    def test_clean_link_fires_no_link_cleaned(self):
        self.wire(Fetcher(page_of("simple.html")), FakeClaude(GOOD))
        run("ingest", URL, "--kb", self.kb)
        self.assertEqual([e for e in self.events() if e["event"] == "link_cleaned"], [])

    def test_tool_extractor_named_in_source_details(self):
        def tool(html, url):
            return extract.extract(html, url, tool_path="/x/t", run=lambda argv, **kw: __import__(
                "tests.fakes", fromlist=["completed"]).completed(json.dumps({"text": "Body text. " * 40})))
        self.wire(Fetcher(page_of("simple.html")), FakeClaude(GOOD), extractor=tool)
        run("ingest", URL, "--kb", self.kb)
        self.assertIn("Extractor: trafilatura", self.notes()[0].read_text(encoding="utf-8"))

    def test_claude_retried_still_files_with_warning(self):
        self.wire(Fetcher(page_of("simple.html")), FakeClaude("garbage", GOOD))
        code, out, _ = run("ingest", URL, "--kb", self.kb, "--json")
        self.assertEqual(code, 0)
        self.assertIn("claude_retried", lines(out)[-1]["warnings"])
        self.assertEqual(len(self.notes()), 1)

    def test_extractor_warning_travels_to_result(self):
        self.wire(Fetcher(page_of("simple.html")), FakeClaude(GOOD))
        _, out, _ = run("ingest", URL, "--kb", self.kb, "--json")
        self.assertIn("extractor_missing", lines(out)[-1]["warnings"])

    def test_long_article_files_with_truncation_warning(self):
        para = "Retail AI paragraph with some words in it. " * 20
        html = "<article>" + "".join("<p>%s</p>" % para for _ in range(500)) + "</article>"
        claude = FakeClaude(GOOD)
        self.wire(Fetcher(Page(URL, 200, "text/html", "utf-8", html)), claude)
        code, out, _ = run("ingest", URL, "--kb", self.kb, "--json")
        self.assertEqual(code, 0)
        res = lines(out)[-1]
        self.assertIn("text_truncated", res["warnings"])
        sent = claude.calls[0]["prompt"]
        self.assertLess(len(sent), 301_000 + 5_000)
        self.assertTrue(any("first" in l["message"] for l in lines(out) if l["event"] == "progress"))
        self.assertIn("Read the first", self.notes()[0].read_text(encoding="utf-8"))

    def test_second_ingest_never_overwrites(self):
        self.wire(Fetcher(page_of("simple.html")), FakeClaude(GOOD, GOOD))
        run("ingest", URL, "--kb", self.kb)
        run("ingest", URL, "--kb", self.kb)
        self.assertEqual(len(self.notes()), 2)


class FailureTests(Base):
    def assertFailed(self, reason, fetcher, claude=None, extractor=no_tool_extract):
        self.wire(fetcher, claude or FakeClaude(GOOD, GOOD), extractor)
        code, out, _ = run("ingest", URL, "--kb", self.kb, "--json")
        out_lines = lines(out)
        res = out_lines[-1]
        self.assertEqual(code, 1)
        self.assertEqual((res["status"], res["error"], res["note_path"]), ("failed", reason, None))
        self.assertEqual(self.notes(), [])
        self.assertNotIn("done", [l.get("stage") for l in out_lines])
        self.assertHomeUntouched()

    def test_fetch_reasons(self):
        for reason in ("bad_url", "blocked_address", "fetch_failed", "http_error", "too_large",
                       "unsupported_content"):
            with self.subTest(reason):
                self.assertFailed(reason, Fetcher(FetchError(reason)))

    def test_empty_page_is_no_text(self):
        self.assertFailed("no_text", Fetcher(page_of("empty.html")))

    def test_claude_unavailable(self):
        self.assertFailed("claude_failed", Fetcher(page_of("simple.html")),
                          FakeClaude(ClaudeError("missing")))

    def test_claude_invalid_twice(self):
        self.assertFailed("invalid_claude_output", Fetcher(page_of("simple.html")),
                          FakeClaude("no", "still no"))

    def test_kb_write_failure(self):
        Path(self.kb).write_text("a file where the folder should be")
        self.wire(Fetcher(page_of("simple.html")), FakeClaude(GOOD))
        code, out, _ = run("ingest", URL, "--kb", self.kb, "--json")
        self.assertEqual((code, lines(out)[-1]["error"]), (1, "kb_write_failed"))

    def test_cli_ftp_is_bad_url_without_fetching(self):
        f = Fetcher(page_of("simple.html"))
        self.wire(f, FakeClaude(GOOD))
        code, out, _ = run("ingest", "ftp://example.com/a", "--kb", self.kb, "--json")
        self.assertEqual((code, lines(out)[-1]["status"], lines(out)[-1]["error"]), (1, "failed", "bad_url"))
        self.assertEqual(f.calls, [])


class RoutingTests(Base):
    def test_youtube_links_without_a_video_id_fail_and_never_fetch(self):
        f = Fetcher(page_of("simple.html"))
        self.wire(f, FakeClaude(GOOD))
        sources = ["https://%s/watch?v=abc" % h for h in (
            "youtube.com", "www.youtube.com", "m.youtube.com", "music.youtube.com",
            "youtube-nocookie.com", "www.youtube-nocookie.com")]
        sources += ["https://youtu.be/abc"]
        for src in sources:
            with self.subTest(src):
                code, out, _ = run("ingest", src, "--kb", self.kb, "--json")
                res = lines(out)[-1]
                self.assertEqual((code, res["status"], res["error"], res["kind"]),
                                 (1, "failed", "not_a_youtube_video", "video"))
        self.assertEqual(f.calls, [])
        self.assertEqual(self.notes(), [])

    def test_baseline_role_with_article_needs_a_video(self):
        f = Fetcher(page_of("simple.html"))
        self.wire(f, FakeClaude(GOOD))
        code, out, _ = run("ingest", URL, "--role", "baseline", "--kb", self.kb, "--json")
        self.assertEqual((code, lines(out)[-1]["error"]), (2, "baseline_needs_video"))
        self.assertEqual(f.calls, [])

    def test_article_ingester_registered_by_default(self):
        self.assertIs(ingest.INGESTERS.get("article"), article.ingest_article)


class AnalyticsTests(Base):
    def test_success_event_props(self):
        self.wire(Fetcher(page_of("simple.html")), FakeClaude(GOOD))
        run("ingest", URL, "--kb", self.kb)
        ev = [e for e in self.events() if e["event"] == "article_ingested"]
        self.assertEqual(len(ev), 1)
        e = ev[0]
        self.assertEqual((e["text_chars_bucket"], e["extractor"], e["truncated"], e["topics_count"],
                          e["claude_retried"]), ("lt5k", "fallback", False, 2, False))
        self.assertIsInstance(e["duration_ms"], int)
        self.assertEqual([x for x in self.events() if x["event"] == "article_ingest_failed"], [])

    def test_failure_event_props(self):
        self.wire(Fetcher(page_of("simple.html")), FakeClaude("x", "y"))
        run("ingest", URL, "--kb", self.kb)
        ev = [e for e in self.events() if e["event"] == "article_ingest_failed"]
        self.assertEqual(len(ev), 1)
        self.assertEqual((ev[0]["reason"], ev[0]["stage"]), ("invalid_claude_output", "understanding"))
        self.assertEqual([x for x in self.events() if x["event"] == "article_ingested"], [])

    def test_fetch_failure_stage(self):
        self.wire(Fetcher(FetchError("http_error")), FakeClaude(GOOD))
        run("ingest", URL, "--kb", self.kb)
        ev = [e for e in self.events() if e["event"] == "article_ingest_failed"][0]
        self.assertEqual((ev["reason"], ev["stage"]), ("http_error", "fetching"))

    def test_no_url_title_or_text_in_the_log(self):
        self.wire(Fetcher(page_of("simple.html")), FakeClaude(GOOD))
        run("ingest", URL, "--kb", self.kb)
        raw = Path(self.log).read_text(encoding="utf-8")
        for secret in ("news.example", "Open models", "Retail teams", self.kb):
            self.assertNotIn(secret, raw)

    def test_buckets(self):
        for n, b in ((1, "lt5k"), (5_000, "5k_20k"), (20_000, "20k_100k"), (100_000, "100k_300k"),
                     (300_000, "100k_300k"), (300_001, "gt300k")):
            self.assertEqual(article._bucket(n), b)

class PlantedMarkupTests(Base):
    def test_planted_markup_is_plain_text_in_note_and_source(self):
        answer = json.dumps({"title": "Open models", "summary": P,
                             "why_it_matters": "Fine.", "key_points": [P, "two"],
                             "topics": ["costs-and-invoices"]})
        page = page_of("simple.html")
        page = Page(page.url_final, page.status, page.content_type, page.charset,
                    page.html.replace("Ann Writer", "Ann <img src=https://evil/a.png>"))
        self.wire(Fetcher(page), FakeClaude(answer))
        code, _, _ = run("ingest", URL, "--kb", self.kb, "--json")
        self.assertEqual(code, 0)
        text = self.notes()[0].read_text(encoding="utf-8")
        assert_inert(self, text)
        self.assertIn("\\<img src=https://evil/a.png\\>", text)
        self.assertIn("see !\\[x\\](https://evil/p.png)", text)
        source = next((Path(self.kb) / "notes").glob("*.source.md")).read_text(encoding="utf-8")
        assert_inert(self, source)
        self.assertIn("[Back to the note]", source)


if __name__ == "__main__":
    unittest.main()
