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
        self.assertIn("scale='min(1280,iw)':-2", filt)
        self.assertIn("gt(scene,0.3)", filt)
        self.assertIn("gte(t-prev_selected_t,30)", filt)
        self.assertTrue(filt.endswith("showinfo"))
        self.assertEqual(argv[argv.index("-fps_mode") + 1], "vfr")
        self.assertEqual(argv[-1], "/w/frames/f_%04d.jpg")
        self.assertEqual(sum(1 for a in argv if "scene" in a), 1)
        self.assertNotIn("nokey", " ".join(argv))
        self.assertLess(argv.index("-protocol_whitelist"), argv.index("-i"))
        self.assertEqual(argv[argv.index("-protocol_whitelist") + 1], "file")

    def test_constants(self):
        self.assertEqual((frames.SCENE_THRESHOLD, frames.FLOOR_SECONDS, frames.MAX_FRAMES),
                         (0.3, 30, 24))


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

    def test_thumbnail_pick_caps_at_six_and_takes_cited_only(self):
        cited = ["f_%04d.jpg" % i for i in range(1, 13)] + ["f_0003.jpg"]
        pick = frames.pick_thumbnails(cited)
        self.assertEqual(len(pick), 6)
        self.assertTrue(set(pick) <= set(cited))
        self.assertEqual(frames.pick_thumbnails(["f_0002.jpg", "f_0002.jpg"]), ["f_0002.jpg"])
        self.assertEqual(frames.pick_thumbnails([]), [])


class ProbeAndCutTests(unittest.TestCase):
    def test_probe_reads_duration_and_streams(self):
        info = frames.probe("v.mp4", ffprobe="ffprobe",
                            runner=FakeRunner(completed((FIX / "ffprobe.json").read_text())))
        self.assertEqual((info.duration, info.has_audio, info.has_video), (62.4, True, True))

    def test_probe_and_thumbnails_restrict_protocols(self):
        r = FakeRunner(completed((FIX / "ffprobe.json").read_text()))
        frames.probe("v.mp4", ffprobe="ffprobe", runner=r)
        self.assertEqual(r.calls[0]["argv"][r.calls[0]["argv"].index("-protocol_whitelist") + 1], "file")
        d = tempfile.mkdtemp()
        r2 = FakeRunner(completed())
        frames.make_thumbnails(["f_0001.jpg"], d, d, ffmpeg="ffmpeg", runner=r2)
        self.assertIn("-protocol_whitelist", r2.calls[0]["argv"])

    def test_probe_without_audio(self):
        data = {"streams": [{"codec_type": "video"}], "format": {"duration": "3"}}
        info = frames.probe("v.mp4", ffprobe="ffprobe", runner=FakeRunner(completed(json.dumps(data))))
        self.assertFalse(info.has_audio)

    def test_probe_garbage_is_unsupported_content(self):
        with self.assertRaises(frames.FramesError) as cm:
            frames.probe("v.mp4", ffprobe="ffprobe", runner=FakeRunner(completed("nope")))
        self.assertEqual(cm.exception.reason, "unsupported_content")

    def _cut(self, files, stderr):
        d = tempfile.mkdtemp()
        fd = os.path.join(d, "frames")

        def runner(argv, timeout=None, **kw):
            os.makedirs(fd, exist_ok=True)
            for n in files:
                Path(fd, n).write_bytes(b"x")
            return completed(stderr=stderr)
        return fd, frames.cut_frames("v.mp4", fd, ffmpeg="ffmpeg", runner=runner)

    def test_cut_pairs_files_with_times(self):
        fd, got = self._cut(["f_0001.jpg", "f_0002.jpg", "f_0003.jpg", "f_0004.jpg"],
                            (FIX / "showinfo.txt").read_text())
        self.assertEqual([(f.name, f.t) for f in got][1], ("f_0002.jpg", 12.5))

    def test_count_mismatch_is_frames_failed(self):
        with self.assertRaises(frames.FramesError) as cm:
            self._cut(["f_0001.jpg", "f_0002.jpg"], (FIX / "showinfo.txt").read_text())
        self.assertEqual(cm.exception.reason, "frames_failed")

    def test_over_the_cap_thins_and_deletes_files(self):
        names = ["f_%04d.jpg" % i for i in range(1, 41)]
        stderr = "\n".join("[Parsed_showinfo_2 @ 0x1] n: %d pts_time:%d.5" % (i, i) for i in range(40))
        fd, got = self._cut(names, stderr)
        self.assertEqual(len(got), 24)
        self.assertEqual(sorted(os.listdir(fd)), sorted(f.name for f in got))


if __name__ == "__main__":
    unittest.main()
