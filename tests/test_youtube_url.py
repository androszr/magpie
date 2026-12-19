import unittest

from magpie import youtube
from magpie.youtube_ingest import (NotAVideoLink, REFUSAL_SENTENCES, canonical_youtube_url,
                                   captions_to_text, format_duration, is_youtube_url,
                                   refusal_sentence)

VID = "dQw4w9WgXcQ"
CANON = "https://www.youtube.com/watch?v=" + VID


class CanonicalTests(unittest.TestCase):
    def test_canonical_watch(self):
        self.assertEqual(canonical_youtube_url("https://www.youtube.com/watch?v=%s" % VID), (VID, CANON))

    def test_canonical_si(self):
        self.assertEqual(canonical_youtube_url("https://youtube.com/watch?v=%s&si=abc123" % VID), (VID, CANON))

    def test_canonical_t_feature(self):
        self.assertEqual(canonical_youtube_url("https://www.youtube.com/watch?v=%s&t=42s&feature=shared" % VID), (VID, CANON))

    def test_canonical_list_index_pp(self):
        self.assertEqual(canonical_youtube_url("https://www.youtube.com/watch?v=%s&list=PL123&index=4&pp=xyz" % VID), (VID, CANON))

    def test_canonical_utm(self):
        self.assertEqual(canonical_youtube_url("https://www.youtube.com/watch?utm_source=x&v=%s&utm_medium=y" % VID), (VID, CANON))

    def test_canonical_youtu_be(self):
        self.assertEqual(canonical_youtube_url("https://youtu.be/%s?si=abc&t=3" % VID), (VID, CANON))

    def test_canonical_shorts(self):
        self.assertEqual(canonical_youtube_url("https://www.youtube.com/shorts/%s?feature=share" % VID), (VID, CANON))

    def test_canonical_live(self):
        self.assertEqual(canonical_youtube_url("https://www.youtube.com/live/%s?si=q" % VID), (VID, CANON))

    def test_canonical_embed(self):
        self.assertEqual(canonical_youtube_url("https://www.youtube.com/embed/%s" % VID), (VID, CANON))

    def test_canonical_mobile(self):
        self.assertEqual(canonical_youtube_url("https://m.youtube.com/watch?v=%s" % VID), (VID, CANON))

    def test_canonical_music(self):
        self.assertEqual(canonical_youtube_url("https://music.youtube.com/watch?v=%s&list=RDAMVM" % VID), (VID, CANON))

    def test_canonical_nocookie_www(self):
        self.assertEqual(canonical_youtube_url("https://www.youtube-nocookie.com/embed/%s" % VID), (VID, CANON))

    def test_canonical_nocookie(self):
        self.assertEqual(canonical_youtube_url("https://youtube-nocookie.com/embed/%s" % VID), (VID, CANON))

    def test_canonical_bare_youtu_be(self):
        self.assertEqual(canonical_youtube_url("youtu.be/%s" % VID), (VID, CANON))

    def test_not_a_video_playlist(self):
        with self.assertRaises(NotAVideoLink):
            canonical_youtube_url("https://www.youtube.com/playlist?list=PL123")

    def test_not_a_video_handle(self):
        with self.assertRaises(NotAVideoLink):
            canonical_youtube_url("https://www.youtube.com/@somechannel")

    def test_not_a_video_channel(self):
        with self.assertRaises(NotAVideoLink):
            canonical_youtube_url("https://www.youtube.com/channel/UC1234567890abcdefghij")

    def test_not_a_video_id10(self):
        with self.assertRaises(NotAVideoLink):
            canonical_youtube_url("https://www.youtube.com/watch?v=" + VID[:10] + "")

    def test_not_a_video_id12(self):
        with self.assertRaises(NotAVideoLink):
            canonical_youtube_url("https://www.youtube.com/watch?v=" + VID + "x")

    def test_is_youtube_url(self):
        self.assertTrue(is_youtube_url("https://youtu.be/" + VID))
        self.assertTrue(is_youtube_url("https://www.youtube.com/@somechannel"))
        self.assertFalse(is_youtube_url("https://example.com/article"))
        self.assertFalse(is_youtube_url("/Users/me/clip.mp4"))


class DurationTests(unittest.TestCase):
    def test_format_duration(self):
        self.assertEqual(format_duration(0), "0:00")
        self.assertEqual(format_duration(59), "0:59")
        self.assertEqual(format_duration(754), "12:34")
        self.assertEqual(format_duration(3600), "1:00:00")
        self.assertEqual(format_duration(3725), "1:02:05")
        self.assertEqual(format_duration(None), "unknown")


class RefusalTests(unittest.TestCase):
    def test_every_reason_has_a_sentence(self):
        for reason in youtube.Reason:
            with self.subTest(reason=reason.value):
                self.assertIn(reason.value, REFUSAL_SENTENCES)

    def test_unknown_value_gets_the_generic_sentence(self):
        s = refusal_sentence("something_new")
        self.assertTrue(s.endswith("."))
        self.assertNotEqual(s, refusal_sentence("bot_check"))

    def test_no_sentence_mentions_cookies(self):
        for reason, sentence in REFUSAL_SENTENCES.items():
            self.assertNotIn("cookie", sentence.lower(), reason)
        self.assertNotIn("cookie", refusal_sentence("nope").lower())
        self.assertNotIn("cookie", refusal_sentence("cookies_unreadable", "chrome").lower())

    def test_the_browser_is_named(self):
        self.assertIn("firefox", refusal_sentence("sign_in_required", "firefox"))


class CaptionsTests(unittest.TestCase):
    def test_vtt_becomes_plain_text_without_rolling_repeats(self):
        vtt = ("WEBVTT\nKind: captions\n\n00:00:00.000 --> 00:00:02.000 align:start\n"
               "hello <c>there</c>\n\n00:00:02.000 --> 00:00:04.000\nhello there\nsecond line\n"
               "\n00:00:04.000 --> 00:00:05.000\nsecond line\nA &amp; B\n")
        self.assertEqual(captions_to_text(vtt), "hello there second line A & B")

    def test_empty_and_non_text(self):
        self.assertEqual(captions_to_text(""), "")
        self.assertEqual(captions_to_text(None), "")


if __name__ == "__main__":
    unittest.main()
