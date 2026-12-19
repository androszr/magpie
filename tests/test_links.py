import unittest

from magpie.links import Scrubbed, scrub_url


class ScrubTests(unittest.TestCase):
    def test_token_removed_and_counted(self):
        r = scrub_url("https://h.example/a?token=abc&id=7")
        self.assertEqual((r.url, r.secrets_removed, r.tracking_removed), ("https://h.example/a?id=7", 1, 0))

    def test_each_secret_name(self):
        for n in ("access_token", "id_token", "refresh_token", "api_key", "apikey", "key", "sig",
                  "signature", "password", "secret", "session", "sid", "code", "token"):
            with self.subTest(n=n):
                self.assertEqual(scrub_url("https://h.example/a?%s=x&p=1" % n).url, "https://h.example/a?p=1")

    def test_case_and_percent_encoded_names(self):
        for q in ("Access_Token=x", "TOKEN=x", "access%5Ftoken=x"):
            with self.subTest(q=q):
                self.assertEqual(scrub_url("https://h.example/a?%s&p=1" % q).url, "https://h.example/a?p=1")

    def test_aws_presigned(self):
        r = scrub_url("https://b.s3.example/f?response-content-disposition=x&X-Amz-Algorithm=a"
                      "&X-Amz-Credential=c&X-Amz-Signature=s&X-Amz-Security-Token=t")
        self.assertEqual(r.url, "https://b.s3.example/f?response-content-disposition=x")
        self.assertEqual(r.secrets_removed, 4)

    def test_google_and_cloudfront(self):
        self.assertEqual(scrub_url("https://h.example/f?X-Goog-Signature=a&X-Goog-Credential=b&n=1").url,
                         "https://h.example/f?n=1")
        self.assertEqual(scrub_url("https://h.example/f?Signature=a&Key-Pair-Id=b").url, "https://h.example/f")

    def test_suffix_rule(self):
        for n in ("oauth_token", "oauth_signature", "google_api_key", "csrf_token"):
            with self.subTest(n=n):
                self.assertEqual(scrub_url("https://h.example/a?%s=x" % n).url, "https://h.example/a")

    def test_userinfo(self):
        for u in ("https://user:pass@host.example/p", "https://user@host.example/p"):
            with self.subTest(u=u):
                r = scrub_url(u)
                self.assertEqual((r.url, r.secrets_removed), ("https://host.example/p", 1))

    def test_fragment(self):
        self.assertEqual(scrub_url("https://h.example/a#access_token=x&state=y").url, "https://h.example/a#state=y")
        self.assertEqual(scrub_url("https://h.example/a#id_token=x").url, "https://h.example/a")
        u = "https://h.example/a#section-2"
        self.assertIs(scrub_url(u).url, u)

    def test_tracking_counted_separately(self):
        r = scrub_url("https://h.example/a?utm_source=a&utm_campaign=b&fbclid=c&gclid=d&mc_eid=e&p=1")
        self.assertEqual((r.url, r.secrets_removed, r.tracking_removed), ("https://h.example/a?p=1", 0, 5))

    def test_order_and_raw_text_kept(self):
        self.assertEqual(scrub_url("https://h.example/a?b=2&a=%20x&utm_source=n&c=").url,
                         "https://h.example/a?b=2&a=%20x&c=")

    def test_everything_removed_no_question_mark(self):
        self.assertEqual(scrub_url("https://h.example/a?token=1&utm_source=2").url, "https://h.example/a")

    def test_secret_wins_over_tracking(self):
        r = scrub_url("https://h.example/a?token=1")
        self.assertEqual((r.secrets_removed, r.tracking_removed), (1, 0))

    def test_unchanged_inputs_are_identical(self):
        for u in ("https://h.example/a?p=1", "HTTPS://www.Example.com/a/",
                  "https://www.youtube.com/watch?v=dQw4w9WgXcQ", "file:///Users/x/film.mov",
                  "ftp://h/a?token=1", "http://[::1/", 5, None):
            with self.subTest(u=u):
                r = scrub_url(u)
                self.assertIs(r.url, u)
                self.assertEqual(r, Scrubbed(u))

    def test_idempotent(self):
        for u in ("https://u:p@h.example/a?X-Amz-Signature=z&id=1&utm_source=n#access_token=t",
                  "https://h.example/a?token=1&utm_source=2", "https://h.example/a?b=2&a=%20x&utm_source=n&c="):
            with self.subTest(u=u):
                once = scrub_url(u).url
                self.assertEqual(scrub_url(once).url, once)
                self.assertEqual(scrub_url(once).secrets_removed, 0)


if __name__ == "__main__":
    unittest.main()
