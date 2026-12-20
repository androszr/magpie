"""Audio on an article page: found, downloaded under the guard, transcribed locally, read."""
import functools
import io
import json
import os
import subprocess
import tempfile
import unittest
from datetime import date
from email.message import Message
from pathlib import Path

from magpie import article, cli, fetch, ingest, media_input, page_audio, transcribe as tr
from magpie.fetch import FetchError, Page

from tests.fakes import FakeClaude
from tests.test_article_ingest import GOOD, Base, no_tool_extract

PUBLIC = lambda host: ["93.184.216.34"]
URL = "https://newsletter.example/p/episode"
AUDIO = "https://api.example/audio/upload/abc/src"
ARTICLE = ("<html><head><title>Episode</title></head><body><article><h1>Episode</h1>"
           + "<p>%s</p>" % ("Show notes about the conversation. " * 20)
           + '<audio src="%s" preload="none"></audio></article></body></html>' % AUDIO.replace("&", "&amp;"))
SRT = "1\n00:00:01,000 --> 00:00:04,000\nWe moved every team to agents.\n\n" \
      "2\n00:59:58,000 --> 01:00:02,000\nThat is the whole story.\n"


class FinderTests(unittest.TestCase):
    def test_audio_element_src(self):
        self.assertEqual(page_audio.find_audio(ARTICLE, URL), AUDIO)

    def test_source_child_and_relative_link(self):
        html = '<audio controls><source src="/media/ep.mp3?a=1&amp;b=2" type="audio/mpeg"></audio>'
        self.assertEqual(page_audio.find_audio(html, URL), "https://newsletter.example/media/ep.mp3?a=1&b=2")

    def test_og_audio_wins(self):
        html = ('<meta property="og:audio" content="https://cdn.example/a.mp3">'
                '<audio src="https://other.example/b.mp3"></audio>')
        self.assertEqual(page_audio.find_audio(html, URL), "https://cdn.example/a.mp3")

    def test_nothing_or_unsafe(self):
        for html in ("<p>no audio</p>", '<audio src="javascript:alert(1)"></audio>',
                     '<audio src="file:///etc/passwd"></audio>',
                     '<audio src="https://u:p@evil.example/a.mp3"></audio>',
                     '<meta property="og:audio" content="data:audio/mp3;base64,AAAA">'):
            self.assertIsNone(page_audio.find_audio(html, URL), html)


class Resp:
    def __init__(self, status=200, ctype="audio/mpeg", body=b"ID3" + b"x" * 100, location=None,
                 length=None):
        self.status, self.body = status, io.BytesIO(body)
        self.headers = Message()
        self.headers["Content-Type"] = ctype
        if location:
            self.headers["Location"] = location
        if length is not None:
            self.headers["Content-Length"] = str(length)
        self.closed = False

    def read(self, n=-1):
        return self.body.read(n)

    def close(self):
        self.closed = True


class Opener:
    def __init__(self, *responses):
        self.responses, self.calls = list(responses), []

    def __call__(self, url, timeout):
        self.calls.append(url)
        return self.responses.pop(0)


class FetchMediaTests(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.mkdtemp()
        self.dest = os.path.join(self.dir, "episode.media")

    def test_follows_redirect_and_writes_file(self):
        op = Opener(Resp(307, "text/plain", b"", location="https://cdn.example/ep.mp3"),
                    Resp(200, "binary/octet-stream", b"ID3data"))
        final = fetch.fetch_media(AUDIO, self.dest, opener=op, resolver=PUBLIC)
        self.assertEqual(final, "https://cdn.example/ep.mp3")
        self.assertEqual(op.calls, [AUDIO, "https://cdn.example/ep.mp3"])
        self.assertEqual(Path(self.dest).read_bytes(), b"ID3data")

    def test_redirect_to_private_address_is_blocked(self):
        op = Opener(Resp(302, "text/plain", b"", location="http://10.0.0.5/ep.mp3"))
        resolver = lambda host: ["10.0.0.5"] if host == "10.0.0.5" else ["93.184.216.34"]
        with self.assertRaises(FetchError) as cm:
            fetch.fetch_media(AUDIO, self.dest, opener=op, resolver=resolver)
        self.assertEqual(cm.exception.reason, "blocked_address")
        self.assertFalse(os.path.exists(self.dest))

    def test_html_is_not_media(self):
        with self.assertRaises(FetchError) as cm:
            fetch.fetch_media(AUDIO, self.dest, opener=Opener(Resp(200, "text/html")), resolver=PUBLIC)
        self.assertEqual(cm.exception.reason, "unsupported_content")

    def test_size_cap_by_header_and_by_body_removes_partial_file(self):
        with self.assertRaises(FetchError) as cm:
            fetch.fetch_media(AUDIO, self.dest, opener=Opener(Resp(length=10_000)), resolver=PUBLIC,
                              max_bytes=50)
        self.assertEqual(cm.exception.reason, "too_large")
        with self.assertRaises(FetchError) as cm:
            fetch.fetch_media(AUDIO, self.dest, opener=Opener(Resp(body=b"x" * 500)), resolver=PUBLIC,
                              max_bytes=50)
        self.assertEqual(cm.exception.reason, "too_large")
        self.assertFalse(os.path.exists(self.dest))

    def test_http_error(self):
        with self.assertRaises(FetchError) as cm:
            fetch.fetch_media(AUDIO, self.dest, opener=Opener(Resp(404)), resolver=PUBLIC)
        self.assertEqual(cm.exception.reason, "http_error")


class GuardTests(unittest.TestCase):
    def test_audio_guard_allows_audio_containers_only(self):
        args = media_input.audio_guard_args()
        self.assertEqual(args[:2], ["-protocol_whitelist", "file"])
        allowed = args[3].split(",")
        self.assertIn("mp3", allowed)
        for bad in ("hls", "concat", "applehttp", "image2"):
            self.assertNotIn(bad, allowed)

    def test_audio_args_take_the_guard(self):
        a = tr.audio_args("ffmpeg", "e.media", "a.wav", media_input.audio_guard_args())
        self.assertEqual(a[a.index("-format_whitelist") + 1], ",".join(media_input.AUDIO_DEMUXERS))
        self.assertEqual(tr.audio_args("ffmpeg", "v.mp4", "a.wav")[a.index("-format_whitelist") + 1],
                         ",".join(media_input.ALLOWED_DEMUXERS))


class ToolRunner:
    """ffmpeg writes the wav, mw writes the srt."""

    def __init__(self, srt=SRT, mw_code=0):
        self.srt, self.mw_code, self.calls = srt, mw_code, []

    def __call__(self, argv, *, input=None, timeout=None, env=None, cwd=None):
        self.calls.append(list(argv))
        if argv[0].endswith("ffmpeg"):
            Path(argv[-1]).write_bytes(b"RIFF")
            return subprocess.CompletedProcess(argv, 0, "", "")
        if self.mw_code == 0:
            Path(argv[argv.index("-o") + 1]).write_text(self.srt, encoding="utf-8")
        return subprocess.CompletedProcess(argv, self.mw_code, "", "")


def locate_all(name):
    return "/opt/homebrew/bin/" + name


class MediaFetcher:
    def __init__(self, error=None):
        self.error, self.calls = error, []

    def __call__(self, url, dest):
        self.calls.append(url)
        if self.error:
            raise self.error
        Path(dest).write_bytes(b"ID3")
        return url


def run(*argv):
    out, err = io.StringIO(), io.StringIO()
    return cli.main(list(argv), out, err), out.getvalue(), err.getvalue()


class IngestTests(Base):
    def wire_audio(self, claude, media, runner, locate=locate_all):
        page = Page(URL, 200, "text/html", "utf-8", ARTICLE)
        ingest.register("article", functools.partial(
            article.ingest_article, fetcher=lambda u: page, extractor=no_tool_extract,
            claude=claude, today=date(2026, 12, 20), media_fetcher=media, runner=runner,
            locate=locate))

    def result(self, out):
        return [json.loads(l) for l in out.splitlines()][-1]

    def test_audio_is_transcribed_and_read_and_kept(self):
        claude, media, runner = FakeClaude(GOOD), MediaFetcher(), ToolRunner()
        self.wire_audio(claude, media, runner)
        code, out, _ = run("ingest", URL, "--kb", self.kb, "--json")
        self.assertEqual(code, 0)
        r = self.result(out)
        self.assertNotIn("audio_not_transcribed", r["warnings"])
        self.assertEqual(media.calls, [AUDIO])
        ffmpeg = runner.calls[0]
        self.assertEqual(ffmpeg[ffmpeg.index("-format_whitelist") + 1],
                         ",".join(media_input.AUDIO_DEMUXERS))
        self.assertIn("--model", runner.calls[1])
        prompt = claude.calls[0]["prompt"]
        self.assertIn(article.AUDIO_HEADING, prompt)
        self.assertIn("We moved every team to agents.", prompt)
        note = Path(r["note_path"]).read_text(encoding="utf-8")
        self.assertIn("Audio: transcribed on this Mac (1:00:02 of speech)", note)
        self.assertNotIn(AUDIO, note)
        source = Path(r["note_path"][:-3] + ".source.md").read_text(encoding="utf-8")
        self.assertIn("## Audio transcript", source)
        self.assertIn("That is the whole story.", source)
        stages = [json.loads(l)["stage"] for l in out.splitlines() if '"progress"' in l]
        self.assertNotIn("transcribing", stages)  # the popover keeps drawing an article
        ev = [e for e in self.events() if e.get("event") == "article_audio"]
        self.assertEqual(len(ev), 1)
        self.assertEqual((ev[0]["outcome"], ev[0]["duration_bucket"]),
                         ("transcribed", "gt60m"))

    def test_failed_download_still_files_the_article(self):
        claude = FakeClaude(GOOD)
        self.wire_audio(claude, MediaFetcher(FetchError("blocked_address")), ToolRunner())
        code, out, _ = run("ingest", URL, "--kb", self.kb, "--json")
        self.assertEqual(code, 0)
        r = self.result(out)
        self.assertIn("audio_not_transcribed", r["warnings"])
        self.assertNotIn(article.AUDIO_HEADING, claude.calls[0]["prompt"])
        self.assertIn("could not be downloaded", Path(r["note_path"]).read_text(encoding="utf-8"))

    def test_unknown_engine_never_downloads(self):
        media = MediaFetcher()
        self.wire_audio(FakeClaude(GOOD), media, ToolRunner())
        Path(os.environ["MAGPIE_SETTINGS"]).write_text(
            json.dumps({"transcribe_model": "mystery:model"}), encoding="utf-8")
        code, out, _ = run("ingest", URL, "--kb", self.kb, "--json")
        self.assertEqual(code, 0)
        self.assertEqual(media.calls, [])
        self.assertIn("audio_not_transcribed", self.result(out)["warnings"])

    def test_missing_tools_never_download(self):
        media = MediaFetcher()
        self.wire_audio(FakeClaude(GOOD), media, ToolRunner(), locate=lambda n: None)
        code, out, _ = run("ingest", URL, "--kb", self.kb, "--json")
        self.assertEqual(code, 0)
        self.assertEqual(media.calls, [])

    def test_transcribe_failure_is_a_warning(self):
        self.wire_audio(FakeClaude(GOOD), MediaFetcher(), ToolRunner(mw_code=1))
        code, out, _ = run("ingest", URL, "--kb", self.kb, "--json")
        self.assertEqual(code, 0)
        self.assertIn("audio_not_transcribed", self.result(out)["warnings"])

    def test_page_without_audio_is_unchanged(self):
        media = MediaFetcher()
        page = Page(URL, 200, "text/html", "utf-8", ARTICLE.replace("<audio", "<span").replace("</audio>", "</span>"))
        ingest.register("article", functools.partial(
            article.ingest_article, fetcher=lambda u: page, extractor=no_tool_extract,
            claude=FakeClaude(GOOD), today=date(2026, 12, 20), media_fetcher=media,
            runner=ToolRunner(), locate=locate_all))
        code, out, _ = run("ingest", URL, "--kb", self.kb, "--json")
        self.assertEqual(code, 0)
        self.assertEqual(media.calls, [])
        self.assertFalse([e for e in self.events() if e.get("event") == "article_audio"])


if __name__ == "__main__":
    unittest.main()
