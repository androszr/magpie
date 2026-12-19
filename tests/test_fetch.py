import http.server
import ssl
import threading
import unittest
import urllib.error

from magpie import fetch
from magpie.fetch import FetchError, Raw, fetch_page

from tests.fakes import FakeRunner, completed

PUBLIC = lambda host: ["93.184.216.34"]


def html_raw(body=b"<html><body>hi</body></html>", ctype="text/html; charset=utf-8", status=200,
             location=None, length=None):
    return Raw(status, ctype, location, length, body)


class Opener:
    def __init__(self, *responses):
        self.responses = list(responses)
        self.calls = []

    def __call__(self, url, timeout, max_bytes):
        self.calls.append(url)
        r = self.responses.pop(0)
        if isinstance(r, BaseException):
            raise r
        return r


def get(url, *responses, **kw):
    return fetch_page(url, opener=Opener(*responses), resolver=kw.pop("resolver", PUBLIC), **kw)


class UrlGuardTests(unittest.TestCase):
    def test_bad_urls(self):
        for url in ("ftp://example.com/a", "file:///etc/hosts", "javascript:alert(1)",
                    "example.com/a", "//example.com/a", "http://", "https://u:p@example.com/a",
                    "https://user@example.com/", "http://example.com:99999/"):
            with self.subTest(url):
                with self.assertRaises(FetchError) as c:
                    get(url, html_raw())
                self.assertEqual(c.exception.reason, "bad_url")

    def test_blocked_addresses(self):
        for addr in ("100.64.0.1", "100.127.255.254", "64:ff9b::7f00:1", "198.18.0.1",
                     "127.0.0.1", "10.1.2.3", "192.168.0.9", "169.254.1.1", "::1",
                     "fc00::1", "fd12::5", "0.0.0.0", "224.0.0.1", "::ffff:127.0.0.1"):
            with self.subTest(addr):
                with self.assertRaises(FetchError) as c:
                    get("https://example.com/", html_raw(), resolver=lambda h, a=addr: [a])
                self.assertEqual(c.exception.reason, "blocked_address")

    def test_one_private_answer_among_public_blocks(self):
        with self.assertRaises(FetchError) as c:
            get("https://example.com/", html_raw(), resolver=lambda h: ["93.184.216.34", "10.0.0.1"])
        self.assertEqual(c.exception.reason, "blocked_address")

    def test_blocked_host_is_never_requested(self):
        op = Opener(html_raw())
        with self.assertRaises(FetchError):
            fetch_page("https://example.com/", opener=op, resolver=lambda h: ["127.0.0.1"])
        self.assertEqual(op.calls, [])

    def test_resolver_failure_is_fetch_failed(self):
        def boom(host):
            raise FetchError("fetch_failed")
        with self.assertRaises(FetchError) as c:
            get("https://nope.invalid/", html_raw(), resolver=boom)
        self.assertEqual(c.exception.reason, "fetch_failed")


class WireUrlTests(unittest.TestCase):
    def test_non_ascii_path_and_space_are_percent_encoded(self):
        opener = Opener(html_raw())
        page = fetch_page("https://de.wikipedia.org/wiki/Straße?q=a b", opener=opener,
                          resolver=PUBLIC)
        self.assertEqual(opener.calls, ["https://de.wikipedia.org/wiki/Stra%C3%9Fe?q=a%20b"])
        self.assertEqual(page.url_final, opener.calls[0])

    def test_non_ascii_redirect_target_is_encoded(self):
        opener = Opener(html_raw(status=301, location="/caf\u00e9"), html_raw())
        fetch_page("https://example.com/", opener=opener, resolver=PUBLIC)
        self.assertEqual(opener.calls[1], "https://example.com/caf%C3%A9")

    def test_plain_url_untouched_and_host_kept(self):
        self.assertEqual(fetch.wire_url("https://example.com/a%20b?x=1#f"),
                         "https://example.com/a%20b?x=1#f")
        self.assertEqual(fetch.wire_url("https://m\u00fcnchen.de/\u00e4"),
                         "https://m\u00fcnchen.de/%C3%A4")

    def test_encoded_path_is_accepted_by_http_client(self):
        import http.client
        conn = http.client.HTTPConnection("example.invalid")
        conn.putrequest("GET", fetch.wire_url("http://example.invalid/wiki/Straße").split(
            "example.invalid", 1)[1])


class RedirectTests(unittest.TestCase):
    def test_follows_redirect_and_reports_final_url(self):
        p = get("https://a.example/x", html_raw(status=301, location="/y", body=b""), html_raw())
        self.assertEqual(p.url_final, "https://a.example/y")

    def test_redirect_to_private_host_refused(self):
        def resolver(host):
            return ["10.0.0.1"] if host == "internal.example" else ["93.184.216.34"]
        op = Opener(html_raw(status=302, location="http://internal.example/admin", body=b""), html_raw())
        with self.assertRaises(FetchError) as c:
            fetch_page("https://a.example/x", opener=op, resolver=resolver)
        self.assertEqual(c.exception.reason, "blocked_address")
        self.assertEqual(op.calls, ["https://a.example/x"])

    def test_redirect_to_other_scheme_refused(self):
        with self.assertRaises(FetchError) as c:
            get("https://a.example/x", html_raw(status=302, location="file:///etc/passwd", body=b""))
        self.assertEqual(c.exception.reason, "bad_url")

    def test_more_than_five_redirects_fail(self):
        hops = [html_raw(status=302, location="/n%d" % i, body=b"") for i in range(7)]
        with self.assertRaises(FetchError) as c:
            get("https://a.example/", *hops)
        self.assertEqual(c.exception.reason, "fetch_failed")

    def test_five_redirects_still_fine(self):
        hops = [html_raw(status=302, location="/n%d" % i, body=b"") for i in range(5)] + [html_raw()]
        self.assertEqual(get("https://a.example/", *hops).status, 200)


class LimitTests(unittest.TestCase):
    def test_content_length_over_cap(self):
        with self.assertRaises(FetchError) as c:
            get("https://a.example/", html_raw(length=10_000_000))
        self.assertEqual(c.exception.reason, "too_large")

    def test_oversize_body_without_length(self):
        with self.assertRaises(FetchError) as c:
            get("https://a.example/", html_raw(body=b"x" * 101), max_bytes=100)
        self.assertEqual(c.exception.reason, "too_large")

    def test_pdf_unsupported(self):
        with self.assertRaises(FetchError) as c:
            get("https://a.example/", html_raw(ctype="application/pdf"))
        self.assertEqual(c.exception.reason, "unsupported_content")

    def test_xhtml_accepted(self):
        self.assertEqual(get("https://a.example/", html_raw(ctype="application/xhtml+xml")).status, 200)

    def test_http_error(self):
        for status in (404, 500):
            with self.subTest(status):
                with self.assertRaises(FetchError) as c:
                    get("https://a.example/", html_raw(status=status))
                self.assertEqual(c.exception.reason, "http_error")

    def test_timeout_and_connection_errors(self):
        for exc in (TimeoutError("t"), ConnectionRefusedError(), urllib.error.URLError("dns")):
            with self.subTest(exc=type(exc).__name__):
                with self.assertRaises(FetchError) as c:
                    get("https://a.example/", exc)
                self.assertEqual(c.exception.reason, "fetch_failed")


class SlowBodyTests(unittest.TestCase):
    class Resp:
        status = 200
        headers = {"Content-Type": "text/html"}

        def __init__(self, clock):
            self.clock = clock

        def read(self, n):
            self.clock.now += 10  # a drip-feed: one byte every ten seconds
            return b"x"

        def close(self):
            pass

    def test_drip_feed_hits_total_deadline(self):
        class Clock:
            now = 0

            def __call__(self):
                return self.now
        clock = Clock()
        with self.assertRaises(FetchError) as c:
            fetch._from_response(self.Resp(clock), 1_000_000, clock=clock, total=60)
        self.assertEqual(c.exception.reason, "fetch_failed")

    def test_fast_body_is_read_whole(self):
        import io
        class R(self.Resp):
            def __init__(self):
                self.b = io.BytesIO(b"<html>ok</html>")
            def read(self, n):
                return self.b.read(n)
        self.assertEqual(fetch._from_response(R(), 1000).body, b"<html>ok</html>")


class DecodeTests(unittest.TestCase):
    def test_header_charset(self):
        p = get("https://a.example/", html_raw("café".encode("latin-1"), "text/html; charset=ISO-8859-1"))
        self.assertEqual((p.html, p.charset), ("café", "iso-8859-1"))

    def test_meta_charset(self):
        body = b'<html><head><meta charset="iso-8859-1"></head>caf\xe9</html>'
        self.assertIn("café", get("https://a.example/", html_raw(body, "text/html")).html)

    def test_http_equiv_charset(self):
        body = b'<meta http-equiv="Content-Type" content="text/html; charset=iso-8859-1">caf\xe9'
        self.assertIn("café", get("https://a.example/", html_raw(body, "text/html")).html)

    def test_utf8_fallback_replaces_bad_bytes(self):
        p = get("https://a.example/", html_raw("café".encode("utf-8") + b"\xff", "text/html"))
        self.assertTrue(p.html.startswith("café"))

    def test_unknown_charset_falls_back(self):
        self.assertEqual(get("https://a.example/", html_raw(b"abc", "text/html; charset=bogus-9")).html, "abc")


class CurlFallbackTests(unittest.TestCase):
    def cert_error(self):
        return urllib.error.URLError(ssl.SSLCertVerificationError("unable to get local issuer"))

    def test_cert_error_uses_curl_without_insecure_flags(self):
        runner = FakeRunner(completed("200\ntext/html; charset=utf-8\n\n"))
        # curl writes the body to its -o file; the fake writes it when called
        orig = runner.__call__

        def call(argv, **kw):
            with open(argv[argv.index("-o") + 1], "wb") as fh:
                fh.write(b"<html>via curl</html>")
            return orig(argv, **kw)
        p = fetch_page("https://a.example/", opener=Opener(self.cert_error()), resolver=PUBLIC, runner=call)
        self.assertIn("via curl", p.html)
        argv = runner.calls[0]["argv"]
        self.assertEqual(argv[0], "/usr/bin/curl")
        self.assertEqual(argv[argv.index("--proto") + 1], "=http,https")
        self.assertEqual(argv[1], "-q")
        for bad in ("-k", "--insecure"):
            self.assertNotIn(bad, argv)

    def test_curl_hops_are_checked_by_us(self):
        def call(argv, **kw):
            return completed("302\ntext/html\nhttp://internal.example/")
        def resolver(host):
            return ["10.0.0.1"] if host == "internal.example" else ["93.184.216.34"]
        with self.assertRaises(FetchError) as c:
            fetch_page("https://a.example/", opener=Opener(self.cert_error()), resolver=resolver, runner=call)
        self.assertEqual(c.exception.reason, "blocked_address")

    def test_curl_failure_is_fetch_failed(self):
        with self.assertRaises(FetchError) as c:
            fetch_page("https://a.example/", opener=Opener(self.cert_error()), resolver=PUBLIC,
                       runner=lambda argv, **kw: completed("", returncode=6))
        self.assertEqual(c.exception.reason, "fetch_failed")

    def test_curl_over_filesize_is_too_large(self):
        with self.assertRaises(FetchError) as c:
            fetch_page("https://a.example/", opener=Opener(self.cert_error()), resolver=PUBLIC,
                       runner=lambda argv, **kw: completed("", returncode=63))
        self.assertEqual(c.exception.reason, "too_large")

    def test_other_errors_do_not_use_curl(self):
        def never(argv, **kw):
            raise AssertionError("curl must not run")
        with self.assertRaises(FetchError):
            fetch_page("https://a.example/", opener=Opener(urllib.error.URLError("refused")),
                       resolver=PUBLIC, runner=never)


class LoopbackServerTests(unittest.TestCase):
    """The real urllib path against an in-process server on 127.0.0.1 (no outside network)."""

    @classmethod
    def setUpClass(cls):
        cls.seen = []
        seen = cls.seen

        class H(http.server.BaseHTTPRequestHandler):
            def do_GET(self):
                seen.append(dict(self.headers))
                if self.path == "/go":
                    self.send_response(302)
                    self.send_header("Location", "/page")
                    self.end_headers()
                    return
                if self.path == "/missing":
                    self.send_response(404)
                    self.end_headers()
                    return
                if self.path == "/big":
                    self.send_response(200)
                    self.send_header("Content-Type", "text/html")
                    self.send_header("Content-Length", "99999999")
                    self.end_headers()
                    return
                if self.path == "/stream":
                    self.send_response(200)
                    self.send_header("Content-Type", "text/html")
                    self.end_headers()
                    self.wfile.write(b"x" * 5000)
                    return
                body = "<html><body>caf\u00e9</body></html>".encode("utf-8")
                self.send_response(200)
                self.send_header("Content-Type", "text/html; charset=utf-8")
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)

            def log_message(self, *a):
                pass

        cls.server = http.server.HTTPServer(("127.0.0.1", 0), H)
        cls.base = "http://127.0.0.1:%d" % cls.server.server_address[1]
        threading.Thread(target=cls.server.serve_forever, daemon=True).start()

    @classmethod
    def tearDownClass(cls):
        cls.server.shutdown()
        cls.server.server_close()

    def test_private_blocked_by_default(self):
        with self.assertRaises(FetchError) as c:
            fetch_page(self.base + "/page")
        self.assertEqual(c.exception.reason, "blocked_address")

    def test_fetch_follows_redirect_and_sends_headers(self):
        self.seen.clear()
        p = fetch_page(self.base + "/go", allow_private=True)
        self.assertEqual(p.url_final, self.base + "/page")
        self.assertIn("café", p.html)
        h = {k.lower(): v for k, v in self.seen[-1].items()}
        self.assertIn("Magpie/0.1", h["user-agent"])
        self.assertEqual(h["accept-encoding"], "identity")
        self.assertNotIn("cookie", h)

    def test_too_large_both_ways(self):
        for path in ("/big", "/stream"):
            with self.subTest(path):
                with self.assertRaises(FetchError) as c:
                    fetch_page(self.base + path, allow_private=True, max_bytes=1000)
                self.assertEqual(c.exception.reason, "too_large")

    def test_404(self):
        with self.assertRaises(FetchError) as c:
            fetch_page(self.base + "/missing", allow_private=True)
        self.assertEqual(c.exception.reason, "http_error")


if __name__ == "__main__":
    unittest.main()
