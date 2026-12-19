import os
import tempfile
import unittest
from pathlib import Path

from magpie import transcribe as tr
from tests.fakes import FakeRunner, completed

FIX = Path(__file__).parent / "fixtures" / "video"


class ModelTests(unittest.TestCase):
    def test_local_models_pass(self):
        for m in ("parakeet-pro:nvidia_parakeet-v3_494MB",
                  "whisperkit:openai_whisper-large-v3-v20240930", "whispercpp:x"):
            with self.subTest(m):
                self.assertEqual(tr.check_local_model(m), m)

    def test_cloud_and_unprefixed_models_are_refused(self):
        for m in ("deepgram:nova-3",
                  "assemblyai:best",
                  "elevenlabs:scribe",
                  "groq:whisper",
                  "openai:whisper-1",
                  "large-v3", "", "parakeet:", "mystery:model"):
            with self.subTest(m):
                with self.assertRaises(tr.TranscribeError) as cm:
                    tr.check_local_model(m)
                self.assertEqual(cm.exception.reason, "transcribe_model_not_local")

    def test_run_mw_argv_always_names_the_model_and_never_persists(self):
        d = tempfile.mkdtemp()
        out = os.path.join(d, "t.srt")
        Path(out).write_text("1\n00:00:01,000 --> 00:00:02,000\nhi\n")
        runner = FakeRunner(completed())
        segs = tr.run_mw("a.wav", "whisperkit:m", out, mw="/x/mw", runner=runner)
        argv = runner.calls[0]["argv"]
        self.assertEqual(argv[:3], ["/x/mw", "transcribe", "a.wav"])
        self.assertEqual(argv[argv.index("--model") + 1], "whisperkit:m")
        self.assertEqual(argv[argv.index("--format") + 1], "srt")
        self.assertEqual(argv[argv.index("-o") + 1], out)
        self.assertNotIn("--persist", argv)
        self.assertEqual(segs, [tr.Segment(1.0, 2.0, "hi")])

    def test_run_mw_refuses_a_cloud_model_without_running(self):
        runner = FakeRunner()
        with self.assertRaises(tr.TranscribeError):
            tr.run_mw("a.wav", "deepgram:nova-3", "o.srt", mw="mw", runner=runner)
        self.assertEqual(runner.calls, [])

    def test_run_mw_failure_is_transcribe_failed(self):
        runner = FakeRunner(completed(returncode=1))
        with self.assertRaises(tr.TranscribeError) as cm:
            tr.run_mw("a.wav", "whispercpp:x", "/nonexistent/o.srt", mw="mw", runner=runner)
        self.assertEqual(cm.exception.reason, "transcribe_failed")

    def test_audio_args_are_16k_mono_wav(self):
        a = tr.audio_args("ffmpeg", "v.mp4", "a.wav")
        for pair in (("-ac", "1"), ("-ar", "16000")):
            self.assertEqual(a[a.index(pair[0]) + 1], pair[1])
        self.assertIn("-vn", a)
        self.assertLess(a.index("-protocol_whitelist"), a.index("-i"))
        self.assertEqual(a[a.index("-protocol_whitelist") + 1], "file")
        self.assertLess(a.index("-format_whitelist"), a.index("-i"))
        self.assertEqual(a[a.index("-format_whitelist") + 1], "mov,matroska")


class SrtTests(unittest.TestCase):
    def test_sample_srt_exact_segments(self):
        segs = tr.parse_srt((FIX / "sample.srt").read_text())
        self.assertEqual(segs, [
            tr.Segment(1.0, 4.5, "Hello and welcome to the talk."),
            tr.Segment(5.25, 9.0, "We start with costs."),
            tr.Segment(3723.4, 3727.0, "An hour in, a decision.")])

    def test_empty_and_garbage_give_no_segments(self):
        self.assertEqual(tr.parse_srt(""), [])
        self.assertEqual(tr.parse_srt("nothing here\n\njust text"), [])

    def test_missing_blank_line_between_cues(self):
        text = "1\n00:00:01,000 --> 00:00:02,000\nA\n2\n00:00:03,000 --> 00:00:04,000\nB\n"
        self.assertEqual([s.text for s in tr.parse_srt(text)], ["A", "B"])

    def test_render_below_and_above_an_hour(self):
        segs = tr.parse_srt((FIX / "sample.srt").read_text())
        lines = tr.render_transcript(segs).split("\n")
        self.assertEqual(lines[0], "[00:01] Hello and welcome to the talk.")
        self.assertEqual(lines[2], "[1:02:03] An hour in, a decision.")


class ChunkTests(unittest.TestCase):
    def segs(self, n, size=100):
        return [tr.Segment(i, i + 1, "x" * size) for i in range(n)]

    def test_chunks_keep_every_segment_whole_and_under_the_cap(self):
        segs = self.segs(50)
        chunks = tr.chunk_segments(segs, 1000)
        self.assertEqual([s for c in chunks for s in c], segs)
        for c in chunks:
            self.assertLessEqual(len(tr.render_transcript(c)), 1000)
        self.assertGreater(len(chunks), 3)

    def test_one_oversized_segment_stands_alone(self):
        segs = [tr.Segment(0, 1, "a" * 50), tr.Segment(1, 2, "b" * 5000), tr.Segment(2, 3, "c" * 50)]
        chunks = tr.chunk_segments(segs, 1000)
        self.assertEqual([len(c) for c in chunks], [1, 1, 1])

    def test_nothing_gives_no_chunks(self):
        self.assertEqual(tr.chunk_segments([], 100), [])


if __name__ == "__main__":
    unittest.main()
