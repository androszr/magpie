import io
import json
import os
import re
import shutil
import stat
import sys
import tempfile
import unittest
from datetime import date
from pathlib import Path
from unittest import mock

from magpie import cli, ingest, kb, kb_index, tools, transcribe as tr, video
from magpie.claude import ClaudeError
from tests.fakes import FakeClaude, FakeOcr, completed
from tests.test_mdsafe import P, assert_inert

FIX = Path(__file__).parent / "fixtures" / "video"
FAKE_TOOLS = Path(__file__).parent / "fakes" / "fake_video_tools.py"
UNDERSTANDING = (FIX / "understanding.json").read_text()
JPEG = b"\xff\xd8\xff\xe0fake\xff\xd9"
LOCAL = {"transcribe_model": "parakeet-pro:nvidia_parakeet-v3_494MB"}


class FakeTools:
    """Stands in for ffmpeg, ffprobe and mw: writes the files the real ones would."""

    def __init__(self, has_audio=True, frames=None, mw_fail=False, srt=None, fail_at=None):
        self.calls = []
        self.has_audio, self.frames, self.mw_fail, self.fail_at = has_audio, frames, mw_fail, fail_at
        self.srt = srt if srt is not None else (FIX / "sample.srt").read_text()

    def names(self):
        return [os.path.basename(c[0]) for c in self.calls]

    def __call__(self, argv, timeout=None, **kw):
        self.calls.append(list(argv))
        name = os.path.basename(argv[0])
        if self.fail_at == name:
            return completed(returncode=1)
        if name == "ffprobe":
            data = json.loads((FIX / "ffprobe.json").read_text())
            if not self.has_audio:
                data["streams"] = [s for s in data["streams"] if s["codec_type"] != "audio"]
            return completed(json.dumps(data))
        if name == "mw":
            if self.mw_fail:
                return completed(returncode=1)
            Path(argv[argv.index("-o") + 1]).write_text(self.srt)
            return completed()
        if "-vn" in argv:
            Path(argv[-1]).write_bytes(b"RIFF")
            return completed()
        if argv[-1].endswith("f_%04d.jpg"):
            text = (FIX / "showinfo.txt").read_text()
            n = self.frames if self.frames is not None else text.count("pts_time:")
            for i in range(1, n + 1):
                Path(argv[-1] % i).write_bytes(JPEG)
            return completed(stderr=text)
        Path(argv[-1]).write_bytes(JPEG)
        return completed()


class Progress:
    def __init__(self):
        self.stages = []

    def progress(self, stage, message=""):
        # lines of one stage in a row (the per-batch slide lines) are one step
        if not self.stages or self.stages[-1] != stage:
            self.stages.append(stage)


class Base(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.dir, True)
        self.kb = os.path.join(self.dir, "kb")
        self.tmp = os.path.join(self.dir, "tmp")
        os.makedirs(self.tmp)
        self.video = os.path.join(self.dir, "clip.mp4")
        Path(self.video).write_bytes(b"not really a video")
        self.events = os.path.join(self.dir, "events.jsonl")
        p = mock.patch.dict(os.environ, {"MAGPIE_ANALYTICS_LOG": self.events,
                                         "MAGPIE_SETTINGS": os.path.join(self.dir, "s.json")})
        p.start()
        self.addCleanup(p.stop)
        q = mock.patch.object(tempfile, "tempdir", self.tmp)
        q.start()
        self.addCleanup(q.stop)

    def run_video(self, tools_=None, claude=None, **kw):
        tools_ = tools_ or FakeTools()
        claude = claude or FakeClaude(UNDERSTANDING)
        kw.setdefault("settings", LOCAL)
        prog = Progress()
        res = video.ingest_video(self.video, kb_dir=self.kb, progress=prog, runner=tools_,
                                 claude=claude, locate=lambda n: "/fake/" + n,
                                 today=date(2026, 12, 19), **kw)
        return res, tools_, claude, prog

    def leftovers(self):
        return [n for n in os.listdir(self.tmp) if n.startswith("magpie-video-")]

    def tracked(self):
        if not os.path.exists(self.events):
            return []
        with open(self.events) as fh:
            return [json.loads(l) for l in fh if l.strip()]

    def note_text(self, res):
        return Path(res.note_path).read_text(encoding="utf-8")


class HappyPathTests(Base):
    def test_note_transcript_and_thumbnails(self):
        res, tools_, claude, prog = self.run_video()
        self.assertEqual((res.status, res.kind, res.warnings), ("ok", "video", []))
        text = self.note_text(res)
        self.assertIn('kind: "video"', text)
        self.assertIn("## What the video shows", text)
        self.assertRegex(text, r"(?m)^- \*\*\[\d\d:\d\d\]\*\*")
        self.assertIn("- **[00:12]** A slide titled Costs", text)
        self.assertIn("- **[01:01]** A live demo", text)
        stem = Path(res.note_path).stem
        self.assertIn("[full transcript](%s.transcript.md)" % stem, text)
        self.assertIn('transcript: "%s.transcript.md"' % stem, text)
        self.assertIn('duration: "01:02"', text)
        side = Path(res.note_path).with_name(stem + ".transcript.md")
        self.assertRegex(side.read_text(), r"(?m)^\[00:01\] Hello")
        thumbs = os.listdir(os.path.join(self.kb, "notes", stem + "-frames"))
        self.assertTrue(thumbs)
        self.assertIn("## Every frame", text)
        for name in thumbs:  # every cut frame is kept and shown in order
            self.assertIn("%s-frames/%s)" % (stem, name), text)
        self.assertEqual(self.leftovers(), [])
        self.assertEqual(prog.stages, ["transcribing", "cutting_frames", "understanding",
                                       "filing", "done"])

    def test_claude_reads_frames_read_only_then_writes_the_note_with_no_tools(self):
        res, tools_, claude, _ = self.run_video()
        self.assertEqual([c["kind"] for c in claude.calls], ["slides", "final"])
        call, final = claude.calls
        self.assertEqual(len(call["add_dirs"]), 1)
        self.assertFalse(call["no_tools"])
        for n in ("f_0001.jpg", "f_0002.jpg", "f_0003.jpg", "f_0004.jpg"):
            self.assertIn(n, call["prompt"])
            self.assertIn(n, final["prompt"])
        self.assertIn(call["add_dirs"][0], call["prompt"])
        self.assertEqual(call["cwd_entries"], [])  # an empty working folder
        self.assertEqual((final["add_dirs"], final["no_tools"]), ([], True))
        self.assertIn("Words on f_0002.jpg", final["prompt"])

    def test_every_frame_reaches_the_transcript_page(self):
        res, *_ = self.run_video()
        side = Path(res.note_path).with_name(Path(res.note_path).stem + ".transcript.md").read_text()
        on_screen = side.split("## On screen")[1]
        entries = [l for l in on_screen.splitlines() if l.startswith("[")]
        self.assertEqual(len(entries), 4)
        self.assertEqual([e.split()[1] for e in entries],
                         ["f_0001.jpg", "f_0002.jpg", "f_0003.jpg", "f_0004.jpg"])
        self.assertTrue(entries[1].startswith("[00:12] f_0002.jpg"))
        self.assertIn("Words on f_0003.jpg", entries[2])

    def test_slides_read_before_reuse_note(self):
        got = []
        existing = self.run_video()[0].note_path
        res, *_ = self.run_video(reuse_note=existing, on_prepared=lambda p, n: got.append(p))
        self.assertEqual(res.status, "ok")
        self.assertEqual([e.frame for e in got[0].slides],
                         ["f_0001.jpg", "f_0002.jpg", "f_0003.jpg", "f_0004.jpg"])

    def test_mw_call_is_local_and_never_persists(self):
        _, tools_, _, _ = self.run_video()
        mw = [c for c in tools_.calls if os.path.basename(c[0]) == "mw"][0]
        self.assertEqual(mw[mw.index("--model") + 1], LOCAL["transcribe_model"])
        self.assertNotIn("--persist", mw)

    def test_article_reader_parses_a_video_note(self):
        res, *_ = self.run_video()
        meta = kb_index.read_note(Path(res.note_path))
        self.assertEqual((meta.kind, meta.title), ("video", "Retail teams move to open models"))
        self.assertEqual(meta.topics, ["models-and-open-source-migration", "costs-and-invoices"])

    def test_listing_skips_transcript_files(self):
        res, *_ = self.run_video()
        listed = [n.rel_path for n in kb_index.list_notes(self.kb)]
        self.assertEqual(listed, ["notes/" + Path(res.note_path).name])

    def test_analytics_events(self):
        self.run_video()
        ev = [e for e in self.tracked() if e["event"] == "video_ingested"][0]
        self.assertEqual((ev["duration_s"], ev["frames_count"], ev["visual_notes_count"],
                          ev["transcript_source"], ev["truncated"]), (62, 4, 2, "mw", False))

    def test_analytics_slide_props_are_counts_and_flags(self):
        self.run_video()
        ev = [e for e in self.tracked() if e["event"] == "video_ingested"][0]
        self.assertEqual((ev["frames_cut"], ev["frame_cap"], ev["slide_calls"], ev["slides_missing"],
                          ev["slides_truncated"]), (4, 120, 1, 0, False))

    def test_frames_thinned_warning(self):
        real = video.frames_mod.cut_frames

        def cut(*a, **k):
            kept, _ = real(*a, **k)
            return kept, 300
        with mock.patch.object(video.frames_mod, "cut_frames", cut):
            res, *_ = self.run_video()
        self.assertIn("frames_thinned", res.warnings)
        self.assertIn("more often than 120 pictures allow", self.note_text(res))

    def test_a_batch_that_cannot_be_read_is_a_warning_not_a_failure(self):
        claude = FakeClaude(UNDERSTANDING, slide_responses=[ClaudeError("timeout")])
        res, *_ = self.run_video(claude=claude)
        self.assertEqual(res.status, "ok")
        self.assertIn("slides_partly_read", res.warnings)
        self.assertEqual([c["kind"] for c in claude.calls], ["slides", "final"])

    def test_with_no_slide_record_the_final_pass_opens_the_pictures_itself(self):
        claude = FakeClaude(UNDERSTANDING, slide_responses=[ClaudeError("timeout")])
        res, *_ = self.run_video(claude=claude)
        self.assertEqual(res.status, "ok")
        final = claude.calls[-1]
        self.assertEqual((len(final["add_dirs"]), final["no_tools"]), (1, False))
        self.assertIn("no slide record was made", final["prompt"])
        self.assertNotIn("not read", final["prompt"])

    def test_a_second_ingest_never_overwrites(self):
        a, *_ = self.run_video()
        b, *_ = self.run_video()
        self.assertNotEqual(a.note_path, b.note_path)
        self.assertEqual(len(kb_index.list_notes(self.kb)), 2)



class OcrReaderTests(Base):
    """The Mac reads the slides: a FakeOcr through the ingest's `ocr=` seam."""

    def test_ocr_reader_means_one_claude_call(self):
        res, _, claude, _ = self.run_video(ocr=FakeOcr())
        self.assertEqual(res.status, "ok")
        self.assertEqual([c["kind"] for c in claude.calls], ["final"])
        side = Path(res.note_path).with_name(Path(res.note_path).stem + ".transcript.md").read_text()
        on_screen = side.split("## On screen")[1]
        self.assertIn("f_0002.jpg \u2014 Title of f_0002.jpg: First point on f_0002.jpg", on_screen)
        self.assertIn("pictures (0 with no text, 0 repeats), read on this Mac", self.note_text(res))
        ev = [e for e in self.tracked() if e["event"] == "video_ingested"][0]
        self.assertEqual((ev["slide_reader"], ev["slide_calls"], ev["ocr_unavailable"], ev["slides_blank"],
                          ev["slides_collapsed"]), ("ocr", 0, "none", 0, 0))
        self.assertLessEqual(ev["look_frames"], 48)
        self.assertIsInstance(ev["ocr_ms"], int)

    def test_all_blank_ocr_record_still_files(self):
        names = ["f_%04d.jpg" % i for i in range(1, 5)]
        res, _, claude, _ = self.run_video(ocr=FakeOcr({n: [] for n in names}))
        self.assertEqual(res.status, "ok")
        final = claude.calls[-1]
        self.assertEqual([c["kind"] for c in claude.calls], ["final"])
        self.assertIn("f_0001.jpg (00:00) \u2014 no text on screen", final["prompt"])
        self.assertNotIn("(no slide record was made:", final["prompt"])
        self.assertEqual((len(final["add_dirs"]), final["no_tools"]), (1, False))   # the look list offers them
        self.assertIn("Pictures to open with the Read tool", final["prompt"])
        ev = [e for e in self.tracked() if e["event"] == "video_ingested"][0]
        self.assertEqual((ev["slides_blank"], ev["look_frames"]), (4, 1))   # one run of blank pictures: its first

    def test_ocr_unavailable_reads_with_claude(self):
        res, _, claude, _ = self.run_video(ocr=FakeOcr(error="run_failed"))
        self.assertEqual(res.status, "ok")
        self.assertEqual([c["kind"] for c in claude.calls], ["slides", "final"])
        self.assertIn("slides_read_by_claude", res.warnings)
        text = self.note_text(res)
        self.assertIn(video.WARNING_WORDS["slides_read_by_claude"], text)
        self.assertIn("read by Claude", text)
        ev = [e for e in self.tracked() if e["event"] == "video_ingested"][0]
        self.assertEqual((ev["slide_reader"], ev["ocr_unavailable"], ev["slide_calls"]), ("claude", "run_failed", 1))

    def test_frame_count_unchanged(self):
        self.run_video()
        self.run_video(ocr=FakeOcr())
        evs = [e for e in self.tracked() if e["event"] == "video_ingested"]
        self.assertEqual([(e["frames_count"], e["frames_cut"]) for e in evs], [(4, 4), (4, 4)])
        self.assertEqual([e["slide_reader"] for e in evs], ["claude", "ocr"])

    def test_a_usage_limit_while_reading_slides_fails_the_ingest_as_claude_limit(self):
        claude = FakeClaude(UNDERSTANDING, slide_responses=[ClaudeError("limit")])
        res, _, claude, _ = self.run_video(claude=claude)
        self.assertEqual((res.status, res.error), ("failed", "claude_limit"))
        self.assertEqual([c["kind"] for c in claude.calls], ["slides"])
        ev = [e for e in self.tracked() if e["event"] == "video_ingest_failed"][0]
        self.assertEqual((ev["reason"], ev["stage"]), ("claude_limit", "understanding"))
        self.assertEqual(self.leftovers(), [])

    def test_the_default_reader_is_off_in_tests(self):
        res, _, claude, _ = self.run_video()
        self.assertEqual([c["kind"] for c in claude.calls], ["slides", "final"])
        self.assertNotIn("slides_read_by_claude", res.warnings)
        ev = [e for e in self.tracked() if e["event"] == "video_ingested"][0]
        self.assertEqual(ev["ocr_unavailable"], "disabled")


class ConcurrentWriteTests(Base):
    def test_another_runs_frames_folder_is_never_removed(self):
        notes = Path(self.kb, "notes")
        notes.mkdir(parents=True)
        stem = "2026-12-19-t"
        other = notes / (stem + "-frames")
        other.mkdir()
        (other / "theirs.jpg").write_bytes(b"x")
        thumb = Path(self.dir, "f_0001.jpg")
        thumb.write_bytes(JPEG)
        note = kb.Note("T", "s", "video", date(2026, 12, 19), [], "a", "b", ["c"],
                       video=kb.VideoBlock("01:00", [("00:01", "f_0001.jpg", "x")],
                                           {"f_0001.jpg": str(thumb)}, "[00:01] hi"))
        with mock.patch.object(Path, "exists", return_value=False):
            path = kb.write_note(self.kb, note)
        self.assertEqual(path.name, stem + "-2.md")
        self.assertEqual([p.name for p in other.iterdir()], ["theirs.jpg"])
        self.assertFalse((notes / (stem + ".transcript.md")).exists())

    def test_note_taken_mid_write_moves_the_whole_set(self):
        # Another run files stem.md after the free-name check: the note must not
        # drift to stem-2.md while its transcript and pictures stay on stem.
        notes = Path(self.kb, "notes")
        notes.mkdir(parents=True)
        stem = "2026-12-19-t"
        (notes / (stem + ".md")).write_text("theirs")
        thumb = Path(self.dir, "f_0001.jpg")
        thumb.write_bytes(JPEG)
        note = kb.Note("T", "s", "video", date(2026, 12, 19), [], "a", "b", ["c"],
                       video=kb.VideoBlock("01:00", [("00:01", "f_0001.jpg", "x")],
                                           {"f_0001.jpg": str(thumb)}, "[00:01] hi"))
        real_exists = Path.exists
        first = {"done": False}

        def exists(p):
            if p.name == stem + ".md" and not first["done"]:
                first["done"] = True
                return False
            return real_exists(p)

        with mock.patch.object(Path, "exists", exists):
            path = kb.write_note(self.kb, note)
        self.assertEqual(path.name, stem + "-2.md")
        self.assertEqual((notes / (stem + ".md")).read_text(), "theirs")
        self.assertFalse((notes / (stem + ".transcript.md")).exists())
        self.assertFalse((notes / (stem + "-frames")).exists())
        self.assertTrue((notes / (stem + "-2.transcript.md")).is_file())
        self.assertTrue((notes / (stem + "-2-frames") / "f_0001.jpg").is_file())
        text = path.read_text()
        self.assertIn(stem + "-2.transcript.md", text)
        self.assertIn(stem + "-2-frames/f_0001.jpg", text)
        self.assertEqual([p.name for p in notes.iterdir() if p.name.startswith(".magpie-note-")], [])


class RefusalTests(Base):
    def test_cloud_model_stops_before_any_tool(self):
        res, tools_, claude, _ = self.run_video(settings={"transcribe_model": "deepgram:nova-3"})
        self.assertEqual((res.status, res.error), ("failed", "transcribe_model_not_local"))
        self.assertEqual(tools_.calls, [])
        self.assertEqual(claude.calls, [])
        self.assertEqual(self.leftovers(), [])

    def test_missing_file(self):
        self.video = os.path.join(self.dir, "nope.mp4")
        res, tools_, *_ = self.run_video()
        self.assertEqual(res.error, "not_found")
        self.assertEqual(tools_.calls, [])

    def test_missing_tool(self):
        res = video.ingest_video(self.video, kb_dir=self.kb, settings=LOCAL, runner=FakeTools(),
                                 claude=FakeClaude(), locate=lambda n: None)
        self.assertEqual(res.error, "tool_missing")

    def test_baseline_role_is_not_implemented(self):
        res, *_ = self.run_video(role="baseline")
        self.assertEqual(res.error, "not_implemented")


class TranscriptSourceTests(Base):
    def test_no_audio_is_frames_only(self):
        res, tools_, *_ = self.run_video(FakeTools(has_audio=False))
        self.assertEqual(res.status, "ok")
        self.assertIn("no_audio", res.warnings)
        self.assertNotIn("mw", tools_.names())
        text = self.note_text(res)
        # no words, but the slides were written down: the page holds only "On screen"
        sides = list(Path(self.kb, "notes").glob("*.transcript.md"))
        self.assertEqual(len(sides), 1)
        self.assertIn("No spoken words were found.", sides[0].read_text())
        self.assertIn("## On screen", sides[0].read_text())

    def test_no_audio_with_captions(self):
        res, *_ = self.run_video(FakeTools(has_audio=False), captions=(FIX / "sample.srt").read_text())
        self.assertEqual(res.warnings, ["transcript_from_captions"])
        self.assertTrue(list(Path(self.kb, "notes").glob("*.transcript.md")))

    def test_mw_failure_falls_back_to_captions_else_fails(self):
        res, *_ = self.run_video(FakeTools(mw_fail=True), captions="1\n00:00:01,000 --> 00:00:02,000\nhi\n")
        self.assertIn("transcript_from_captions", res.warnings)
        res, *_ = self.run_video(FakeTools(mw_fail=True))
        self.assertEqual((res.status, res.error), ("failed", "transcribe_failed"))
        self.assertEqual(self.leftovers(), [])


class LongTalkTests(Base):
    def long_srt(self, minutes_chars):
        lines, t, i = [], 0, 1
        total = 0
        while total < minutes_chars:
            text = "word " * 40
            lines.append("%d\n00:%02d:%02d,000 --> 00:%02d:%02d,500\n%s\n" % (
                i, t // 60 % 60, t % 60, t // 60 % 60, t % 60, text.strip()))
            total += len(text) + 9
            t += 1
            i += 1
        return "\n".join(lines)

    POINTS = json.dumps({"points": [{"t": "00:05", "text": "a point"}]})

    def test_150k_chars_is_chunked_then_one_final_call(self):
        claude = FakeClaude(*([self.POINTS] * 4 + [UNDERSTANDING]))
        res, *_ = self.run_video(FakeTools(srt=self.long_srt(150_000)), claude)
        self.assertEqual(res.status, "ok")
        chunk_calls = [c for c in claude.calls[:-1] if c["kind"] == "final"]
        self.assertGreaterEqual(len(chunk_calls), 3)
        final = claude.calls[-1]
        self.assertTrue(final["no_tools"])  # the final call works from the written slide record
        self.assertEqual(final["add_dirs"], [])
        self.assertIn("[00:05] a point", final["prompt"])
        self.assertNotIn("word word word word", final["prompt"].split("TEXT_START")[-1][:200])
        self.assertNotIn("transcript_truncated", res.warnings)

    def test_over_eight_chunks_is_truncated_with_a_warning(self):
        claude = FakeClaude(*([self.POINTS] * 8 + [UNDERSTANDING]))
        res, *_ = self.run_video(FakeTools(srt=self.long_srt(400_000)), claude)
        self.assertEqual(res.status, "ok")
        self.assertEqual(len([c for c in claude.calls[:-1] if c["kind"] == "final"]), 8)
        self.assertIn("transcript_truncated", res.warnings)
        self.assertIn("only the first 8 pieces", self.note_text(res))


class VisualNotesTests(Base):
    def reply(self, notes):
        obj = json.loads(UNDERSTANDING)
        obj["visual_notes"] = notes
        return json.dumps(obj)

    def test_unknown_frame_is_dropped_with_a_warning(self):
        claude = FakeClaude(self.reply([{"frame": "f_0002.jpg", "observation": "real"},
                                        {"frame": "f_9999.jpg", "observation": "invented"}]))
        res, *_ = self.run_video(claude=claude)
        self.assertIn("visual_note_unknown_frame", res.warnings)
        text = self.note_text(res)
        self.assertIn("real", text)
        self.assertNotIn("invented", text)

    def test_empty_notes_retry_once_then_warn(self):
        claude = FakeClaude(self.reply([]), self.reply([]))
        res, *_ = self.run_video(claude=claude)
        self.assertEqual([c["kind"] for c in claude.calls], ["slides", "final", "final"])
        self.assertIn("no_visual_notes", res.warnings)
        self.assertEqual(res.status, "ok")
        self.assertNotIn("## What the video shows", self.note_text(res))

    def test_retry_that_fixes_it_has_no_warning(self):
        claude = FakeClaude(self.reply([]), UNDERSTANDING)
        res, *_ = self.run_video(claude=claude)
        self.assertNotIn("no_visual_notes", res.warnings)
        self.assertEqual([c["kind"] for c in claude.calls], ["slides", "final", "final"])

    def test_time_comes_from_code_not_claude(self):
        claude = FakeClaude(self.reply([{"frame": "f_0003.jpg", "observation": "x", "t": "99:99"}]))
        res, *_ = self.run_video(claude=claude)
        self.assertIn("- **[00:31]** x", self.note_text(res))


class FailureTests(Base):
    def assert_failed(self, res, reason, stage):
        self.assertEqual((res.status, res.error), ("failed", reason))
        self.assertEqual(self.leftovers(), [])
        ev = [e for e in self.tracked() if e["event"] == "video_ingest_failed"]
        self.assertEqual((ev[-1]["reason"], ev[-1]["stage"]), (reason, stage))
        self.assertEqual(os.listdir(os.path.join(self.kb, "notes")) if os.path.isdir(self.kb) else [], [])

    def test_playlist_file_is_refused_before_any_decode(self):
        class T(FakeTools):
            def __call__(s, argv, timeout=None, **kw):
                if os.path.basename(argv[0]) == "ffprobe":
                    s.calls.append(list(argv))
                    data = json.loads((FIX / "ffprobe.json").read_text())
                    data["format"]["format_name"] = "concat"
                    return completed(json.dumps(data))
                return FakeTools.__call__(s, argv, timeout)
        claude = FakeClaude(UNDERSTANDING)
        res, tools_, *_ = self.run_video(T(), claude=claude)
        self.assert_failed(res, "unsupported_video_format", "transcribing")
        self.assertEqual(tools_.names(), ["ffprobe"])
        self.assertEqual(claude.calls, [])

    def test_transcribing(self):
        res, *_ = self.run_video(FakeTools(mw_fail=True))
        self.assert_failed(res, "transcribe_failed", "transcribing")

    def test_cutting_frames_ffmpeg_fails(self):
        class T(FakeTools):
            def __call__(s, argv, timeout=None, **kw):
                if argv[-1].endswith("f_%04d.jpg"):
                    s.calls.append(argv)
                    return completed(returncode=1)
                return FakeTools.__call__(s, argv, timeout)
        res, *_ = self.run_video(T())
        self.assert_failed(res, "frames_failed", "cutting_frames")

    def test_count_mismatch_is_frames_failed(self):
        res, *_ = self.run_video(FakeTools(frames=2))
        self.assert_failed(res, "frames_failed", "cutting_frames")

    def test_understanding(self):
        res, *_ = self.run_video(claude=FakeClaude(ClaudeError("exit_nonzero")))
        self.assert_failed(res, "claude_failed", "understanding")
        res, *_ = self.run_video(claude=FakeClaude("no json", "still none"))
        self.assertEqual(res.error, "invalid_claude_output")

    def test_filing(self):
        with mock.patch.object(kb, "write_note", side_effect=OSError("disk")):
            res, *_ = self.run_video()
        self.assert_failed(res, "kb_write_failed", "filing")

    def test_unexpected_exception_still_cleans_up(self):
        with mock.patch.object(video.understand_mod, "understand_video", side_effect=RuntimeError("x")):
            with self.assertRaises(RuntimeError):
                self.run_video()
        self.assertEqual(self.leftovers(), [])

    def test_unreadable_video(self):
        class T(FakeTools):
            def __call__(s, argv, timeout=None, **kw):
                if os.path.basename(argv[0]) == "ffprobe":
                    return completed("garbage")
                return FakeTools.__call__(s, argv, timeout)
        res, *_ = self.run_video(T())
        self.assertEqual(res.error, "unsupported_content")


class CliTests(Base):
    def make_bin(self):
        bin_dir = os.path.join(self.dir, "bin")
        os.makedirs(bin_dir)
        for name in ("ffmpeg", "ffprobe", "mw", "claude"):
            p = os.path.join(bin_dir, name)
            with open(p, "w") as fh:
                fh.write('#!/bin/sh\nexec "%s" "%s" %s "$@"\n' % (sys.executable, FAKE_TOOLS, name))
            os.chmod(p, os.stat(p).st_mode | stat.S_IEXEC)
        return bin_dir

    def run_cli(self, *argv):
        out, err = io.StringIO(), io.StringIO()
        code = cli.main(list(argv), out, err)
        return code, out.getvalue(), err.getvalue()

    def test_cli_with_fake_executables(self):
        bin_dir = self.make_bin()
        with mock.patch.dict(os.environ, {"PATH": bin_dir + os.pathsep + os.environ["PATH"]}):
            code, out, err = self.run_cli("ingest", self.video, "--kb", self.kb, "--json")
        lines = [json.loads(l) for l in out.splitlines()]
        self.assertEqual(code, 0, err)
        self.assertEqual((lines[-1]["status"], lines[-1]["kind"]), ("ok", "video"))
        stages = [l["stage"] for l in lines if l["event"] == "progress"]
        stages = [x for i, x in enumerate(stages) if i == 0 or x != stages[i - 1]]
        self.assertEqual(stages, ["queued", "transcribing", "cutting_frames", "understanding",
                                 "filing", "done"])
        self.assertTrue(Path(lines[-1]["note_path"]).is_file())

    def test_txt_input_is_unsupported(self):
        txt = os.path.join(self.dir, "notes.txt")
        Path(txt).write_text("hi")
        code, out, _ = self.run_cli("ingest", txt, "--kb", self.kb, "--json")
        last = json.loads(out.splitlines()[-1])
        self.assertEqual((code, last["status"], last["error"]), (1, "failed", "unsupported_input"))

    def test_missing_video_file_is_not_found(self):
        code, out, _ = self.run_cli("ingest", os.path.join(self.dir, "gone.mp4"), "--kb", self.kb, "--json")
        self.assertEqual(json.loads(out.splitlines()[-1])["error"], "not_found")

    def test_youtube_link_without_a_video_id_is_refused(self):
        code, out, _ = self.run_cli("ingest", "https://youtu.be/abc", "--kb", self.kb, "--json")
        self.assertEqual(json.loads(out.splitlines()[-1])["error"], "not_a_youtube_video")

class PlantedMarkupTests(Base):
    def test_note_and_transcript_show_planted_markup_as_text(self):
        srt = "1\n00:00:01,000 --> 00:00:04,500\n%s\n" % P
        obj = json.loads(UNDERSTANDING)
        obj["summary"] = P
        obj["visual_notes"] = [{"frame": "f_0002.jpg", "observation": P}]
        res, *_ = self.run_video(tools_=FakeTools(srt=srt), claude=FakeClaude(json.dumps(obj)))
        self.assertEqual(res.status, "ok")
        text = self.note_text(res)
        stem = Path(res.note_path).stem
        side = Path(res.note_path).with_name(stem + ".transcript.md").read_text(encoding="utf-8")
        assert_inert(self, text)
        assert_inert(self, side)
        self.assertRegex(side, r"(?m)^\[00:01\] see !\\\[x\\\]")
        self.assertIn("[full transcript](%s.transcript.md)" % stem, text)
        self.assertRegex(text, r"(?m)^  !\[\d\d:\d\d\]\(%s-frames/" % re.escape(stem))


if __name__ == "__main__":
    unittest.main()
