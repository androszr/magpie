import json
import os
import tempfile
import unittest
from pathlib import Path

from magpie import frames
from tests.fakes import FakeRunner, completed

FIX = Path(__file__).parent / "fixtures" / "video"


class ArgsTests(unittest.TestCase):
    def test_ffmpeg_args_one_filter_element(self):
        argv = frames.build_ffmpeg_args("/x/ffmpeg", "v.mp4", "/w/frames")
        filt = argv[argv.index("-vf") + 1]
        self.assertIn("scale='min(1568,iw)':-2", filt)
        self.assertIn("gt(scene,0.1)*gte(t-prev_selected_t,1)", filt)
        self.assertIn("gte(t-prev_selected_t,3)", filt)
        self.assertTrue(filt.endswith("mpdecimate,showinfo"))
        self.assertEqual(argv[argv.index("-fps_mode") + 1], "vfr")
        self.assertEqual(argv[-1], "/w/frames/f_%04d.jpg")
        self.assertEqual(sum(1 for a in argv if "scene" in a), 1)
        self.assertNotIn("nokey", " ".join(argv))
        self.assertLess(argv.index("-protocol_whitelist"), argv.index("-i"))
        self.assertEqual(argv[argv.index("-format_whitelist") + 1], "mov,matroska")
        self.assertLess(argv.index("-format_whitelist"), argv.index("-i"))
        self.assertEqual(argv[argv.index("-protocol_whitelist") + 1], "file")

    def test_constants(self):
        self.assertEqual((frames.SCENE_THRESHOLD, frames.FLOOR_SECONDS, frames.MIN_FRAMES,
                          frames.MAX_FRAMES, frames.LOOK_FRAMES), (0.1, 3, 120, 2400, 48))


class ShowinfoTests(unittest.TestCase):
    def test_fixture_times(self):
        self.assertEqual(frames.parse_showinfo((FIX / "showinfo.txt").read_text()),
                         [0.0, 12.5, 31.0625, 61.25])

    def test_noise_gives_nothing(self):
        self.assertEqual(frames.parse_showinfo("frame=1 pts_time:5 elsewhere"), [])
        self.assertEqual(frames.parse_showinfo(""), [])


class ThinTests(unittest.TestCase):
    def test_small_lists_come_back_whole(self):
        self.assertEqual(frames.thin_evenly([1, 2, 3], 5), [1, 2, 3])
        self.assertEqual(frames.thin_evenly([1, 2, 3], 3), [1, 2, 3])

    def test_k_one_and_empty(self):
        self.assertEqual(frames.thin_evenly([1, 2, 3], 1), [1])
        self.assertEqual(frames.thin_evenly([], 5), [])

    def test_forty_to_twenty_four(self):
        items = list(range(40))
        out = frames.thin_evenly(items, 24)
        self.assertEqual(len(out), 24)
        self.assertEqual((out[0], out[-1]), (0, 39))
        self.assertEqual(out, sorted(set(out)))



def _probe_answer(format_name="mov,mp4,m4a,3gp,3g2,mj2", **extra):
    fmt = {"duration": "1"}
    if format_name is not None:
        fmt["format_name"] = format_name
    fmt.update(extra)
    return completed(json.dumps({"streams": [{"codec_type": "video"}], "format": fmt}))


class FormatGuardTests(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.mkdtemp()
        self.addCleanup(__import__("shutil").rmtree, self.dir, True)
        self.trap = os.path.join(self.dir, "trap.mp4")

    def refused(self, proc, text="x"):
        Path(self.trap).write_text(text)
        with self.assertRaises(frames.FramesError) as cm:
            frames.probe(self.trap, ffprobe="ffprobe", runner=FakeRunner(proc))
        self.assertEqual(cm.exception.reason, "unsupported_video_format")
        return cm.exception

    def test_concat_list_is_refused(self):
        self.refused(_probe_answer("concat"), "ffconcat version 1.0\nfile '/etc/hosts'\n")

    def test_hls_playlist_is_refused(self):
        self.refused(_probe_answer("hls"), "#EXTM3U\n#EXTINF:1,\n/etc/hosts\n#EXT-X-ENDLIST\n")

    def test_whitelist_refusal_on_stderr_is_refused(self):
        self.refused(completed("{}", returncode=1,
                               stderr="[concat @ 0x1] Format not on whitelist 'mov,matroska'\n"))

    def test_damaged_video_is_unsupported_content(self):
        Path(self.trap).write_text("x")
        proc = completed("{\n\n}\n", returncode=1,
                         stderr="[mov,mp4,m4a,3gp,3g2,mj2 @ 0x1] moov atom not found\n")
        with self.assertRaises(frames.FramesError) as cm:
            frames.probe(self.trap, ffprobe="ffprobe", runner=FakeRunner(proc))
        self.assertEqual(cm.exception.reason, "unsupported_content")

    def test_empty_answer_from_no_allowed_demuxer_is_refused(self):
        self.refused(completed("{\n\n}\n", returncode=1,
                               stderr="/x/hls.m3u8: Invalid data found when processing input\n"))

    def test_missing_format_name_is_refused(self):
        self.refused(_probe_answer(None))

    def test_unknown_and_lookalike_formats_are_refused(self):
        for name in ("dash", "image2", "imf", "mp3", "mp4mov", "", None, ["mov"]):
            with self.subTest(name=name):
                self.refused(_probe_answer(name))

    def test_mp4_and_mkv_family_pass(self):
        for name in ("mov,mp4,m4a,3gp,3g2,mj2", "matroska,webm", "MOV,MP4"):
            with self.subTest(name=name):
                info = frames.probe("v.mp4", ffprobe="ffprobe", runner=FakeRunner(_probe_answer(name)))
                self.assertTrue(info.has_video)

    def test_probe_and_ffmpeg_args_restrict_formats(self):
        r = FakeRunner(_probe_answer())
        frames.probe("v.mp4", ffprobe="ffprobe", runner=r)
        for argv, stop in ((r.calls[0]["argv"], "v.mp4"),
                           (frames.build_ffmpeg_args("ffmpeg", "v.mp4", "/d"), "-i")):
            self.assertEqual(argv[argv.index("-format_whitelist") + 1], "mov,matroska")
            self.assertEqual(argv[argv.index("-protocol_whitelist") + 1], "file")
            self.assertLess(argv.index("-format_whitelist"), argv.index(stop))
            self.assertLess(argv.index("-protocol_whitelist"), argv.index(stop))

    def test_refusal_detail_names_no_path(self):
        e = self.refused(_probe_answer("concat"))
        self.assertNotIn("trap.mp4", str(e))
        self.assertNotIn(self.dir, str(e))
        self.assertNotIn("concat", str(e))


class ProbeAndCutTests(unittest.TestCase):
    def test_probe_reads_duration_and_streams(self):
        info = frames.probe("v.mp4", ffprobe="ffprobe",
                            runner=FakeRunner(completed((FIX / "ffprobe.json").read_text())))
        self.assertEqual((info.duration, info.has_audio, info.has_video), (62.4, True, True))

    def test_probe_restricts_protocols(self):
        r = FakeRunner(completed((FIX / "ffprobe.json").read_text()))
        frames.probe("v.mp4", ffprobe="ffprobe", runner=r)
        self.assertEqual(r.calls[0]["argv"][r.calls[0]["argv"].index("-protocol_whitelist") + 1], "file")

    def test_probe_without_audio(self):
        data = {"streams": [{"codec_type": "video"}], "format": {"duration": "3", "format_name": "mov,mp4,m4a,3gp,3g2,mj2"}}
        info = frames.probe("v.mp4", ffprobe="ffprobe", runner=FakeRunner(completed(json.dumps(data))))
        self.assertFalse(info.has_audio)

    def test_probe_garbage_is_unsupported_content(self):
        with self.assertRaises(frames.FramesError) as cm:
            frames.probe("v.mp4", ffprobe="ffprobe", runner=FakeRunner(completed("nope")))
        self.assertEqual(cm.exception.reason, "unsupported_content")

    def _cut(self, files, stderr, duration=0.0):
        d = tempfile.mkdtemp()
        fd = os.path.join(d, "frames")

        def runner(argv, timeout=None, **kw):
            os.makedirs(fd, exist_ok=True)
            for n in files:
                Path(fd, n).write_bytes(b"x")
            return completed(stderr=stderr)
        return fd, frames.cut_frames("v.mp4", fd, ffmpeg="ffmpeg", runner=runner, duration=duration)

    def test_cut_pairs_files_with_times(self):
        fd, (got, cut) = self._cut(["f_0001.jpg", "f_0002.jpg", "f_0003.jpg", "f_0004.jpg"],
                                   (FIX / "showinfo.txt").read_text())
        self.assertEqual([(f.name, f.t) for f in got][1], ("f_0002.jpg", 12.5))
        self.assertEqual(cut, 4)

    def test_count_mismatch_is_frames_failed(self):
        with self.assertRaises(frames.FramesError) as cm:
            self._cut(["f_0001.jpg", "f_0002.jpg"], (FIX / "showinfo.txt").read_text())
        self.assertEqual(cm.exception.reason, "frames_failed")

    def test_over_the_cap_thins_and_deletes_files(self):
        names = ["f_%04d.jpg" % i for i in range(1, 151)]
        stderr = "\n".join("[Parsed_showinfo_2 @ 0x1] n: %d pts_time:%d.5" % (i, i) for i in range(150))
        fd, (got, cut) = self._cut(names, stderr)
        self.assertEqual(len(got), frames.MIN_FRAMES)  # 150 s may keep 120
        self.assertEqual(cut, 150)
        self.assertEqual(sorted(os.listdir(fd)), sorted(f.name for f in got))

    def test_the_probed_length_sets_the_cap(self):
        names = ["f_%04d.jpg" % i for i in range(1, 151)]
        stderr = "\n".join("[Parsed_showinfo_2 @ 0x1] n: %d pts_time:%d.5" % (i, i) for i in range(150))
        fd, (got, cut) = self._cut(names, stderr, duration=600)  # ten minutes may keep 200
        self.assertEqual((len(got), cut), (150, 150))

    def test_five_digit_names_are_paired(self):
        names = ["f_9999.jpg", "f_10000.jpg"]
        stderr = "\n".join("[Parsed_showinfo_2 @ 0x1] n: %d pts_time:%d" % (i, i) for i in range(2))
        fd, (got, cut) = self._cut(names, stderr)
        self.assertEqual([f.name for f in got], ["f_9999.jpg", "f_10000.jpg"])
        self.assertEqual([f.t for f in got], [0.0, 1.0])



class CapTests(unittest.TestCase):
    def test_the_cap_grows_with_the_video(self):
        self.assertEqual(frames.frame_cap(0), frames.MIN_FRAMES)
        self.assertEqual(frames.frame_cap(20 * 60), 400)  # twenty a minute
        self.assertEqual(frames.frame_cap(23 * 60 + 1), 461)
        self.assertEqual(frames.frame_cap(10 * 60 * 60), frames.MAX_FRAMES)

    def test_a_busy_video_loses_backup_pictures_before_slide_changes(self):
        F = frames.Frame
        cut = [F("first", 0.0)]
        t = 0.0
        for i in range(10):
            t += 1.3
            cut.append(F("c%d" % i, t))
            t += 3.0
            cut.append(F("b%d" % i, t))
        t += 2.0
        cut.append(F("last", t))
        kept = [f.name for f in frames.thin_for_cap(cut, 16)]
        self.assertEqual(len(kept), 16)
        self.assertTrue(all("c%d" % i in kept for i in range(10)))
        self.assertEqual((kept[0], kept[-1]), ("first", "last"))
        self.assertEqual(frames.thin_for_cap(cut, 100), cut)
        few = frames.thin_for_cap(cut, 5)
        self.assertEqual(len(few), 5)
        self.assertFalse(any(f.name.startswith("b") for f in few))

    def test_a_backup_picture_is_told_from_a_change(self):
        self.assertTrue(frames.is_floor_pick(10.0, 13.0) and frames.is_floor_pick(10.0, 19.04))
        self.assertFalse(frames.is_floor_pick(10.0, 11.3) or frames.is_floor_pick(10.0, 14.5))

    def test_claude_is_offered_at_most_look_frames(self):
        cut = [frames.Frame("f_%04d.jpg" % i, i * 4.0) for i in range(200)]
        self.assertEqual(len(frames.look_frames(cut)), frames.LOOK_FRAMES)
        self.assertEqual(frames.look_frames(cut[:10]), cut[:10])


if __name__ == "__main__":
    unittest.main()
