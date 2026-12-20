import fcntl
import hashlib
import json
import time
import os
import shutil
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from magpie import frames as frames_mod, slide_ocr, tools
from magpie.slide_ocr import OcrLine, OcrUnavailable
from tests.fakes import completed

FIX = Path(__file__).parent / "fixtures" / "ocr"
NAMES = ["f_%04d.jpg" % i for i in range(1, 13)]
FRAMES = [(n, i * 10.0) for i, n in enumerate(NAMES)]


def fixture_read():
    return slide_ocr.parse_output((FIX / "helper_output.ndjson").read_text(), NAMES)


def word(i, j):
    """A short line unlike any other (consecutive look-alikes would collapse as repeats)."""
    return hashlib.sha256(("%d-%d" % (i, j)).encode()).hexdigest()[:8]


def ndjson(*frames, header=None):
    head = header if header is not None else {"schema": 1, "languages": ["pl-PL", "en-US"]}
    return "\n".join([json.dumps(head)] + [json.dumps(f) for f in frames]) + "\n"


def fixture_record():
    return slide_ocr.build_record(FRAMES, fixture_read(), max_chars=2000)


class Toolchain:
    """A fake runner for xcode-select, xcrun and the compiled helper."""

    def __init__(self, select_rc=0, swiftc_rc=0, compile_rc=0, compile_raises=None, helper=None):
        self.calls = []
        self.select_rc, self.swiftc_rc, self.compile_rc = select_rc, swiftc_rc, compile_rc
        self.compile_raises, self.helper = compile_raises, helper
        self.dev = tempfile.mkdtemp()

    def __call__(self, argv, *, input=None, timeout=None, env=None, cwd=None):
        self.calls.append({"argv": list(argv), "input": input, "timeout": timeout})
        if argv[0] == slide_ocr.XCODE_SELECT:
            return completed(self.dev + "\n", self.select_rc)
        if argv[:2] == [slide_ocr.XCRUN, "--find"]:
            return completed("/x/swiftc\n", self.swiftc_rc)
        if argv[:2] == [slide_ocr.XCRUN, "swiftc"]:
            if self.compile_raises:
                raise self.compile_raises
            if self.compile_rc == 0:
                Path(argv[argv.index("-o") + 1]).write_bytes(b"#!/bin/sh\n")
            return completed("", self.compile_rc)
        return self.helper(argv, input) if self.helper else completed("", 1)


class Base(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.dir, True)
        env = {"MAGPIE_SETTINGS": os.path.join(self.dir, "settings.json")}
        p = mock.patch.dict(os.environ, env)
        p.start()
        self.addCleanup(p.stop)
        os.environ.pop(slide_ocr.SWITCH, None)   # restored by patch.dict on cleanup


class CompileTests(Base):
    def test_cache_key_is_sha256_prefix_of_source(self):
        src = slide_ocr.SOURCE.read_bytes()
        self.assertEqual(slide_ocr.cache_key(src), hashlib.sha256(src).hexdigest()[:16])
        self.assertEqual(len(slide_ocr.cache_key(src)), 16)
        self.assertNotEqual(slide_ocr.cache_key(src), slide_ocr.cache_key(src + b"\n"))

    def test_helper_path_under_settings_folder(self):
        src = slide_ocr.SOURCE.read_bytes()
        path = slide_ocr.helper_path(src)
        self.assertEqual(path, Path(self.dir) / "tools" / ("slide-ocr-" + slide_ocr.cache_key(src)) / "magpie-ocr")

    def test_disabled_switch_touches_nothing(self):
        os.environ[slide_ocr.SWITCH] = "off"
        runner = Toolchain()
        with self.assertRaises(OcrUnavailable) as cm:
            slide_ocr.ensure_helper(runner=runner)
        self.assertEqual(cm.exception.reason, "disabled")
        self.assertEqual(runner.calls, [])
        self.assertFalse(os.path.exists(os.path.join(self.dir, "tools")))

    def test_no_toolchain_when_xcode_select_fails(self):
        runner = Toolchain(select_rc=2)
        with self.assertRaises(OcrUnavailable) as cm:
            slide_ocr.ensure_helper(runner=runner)
        self.assertEqual(cm.exception.reason, "no_toolchain")
        self.assertEqual([c["argv"] for c in runner.calls], [[slide_ocr.XCODE_SELECT, "-p"]])

    def test_no_toolchain_when_the_named_folder_is_missing(self):
        runner = Toolchain()
        runner.dev = os.path.join(self.dir, "gone")
        with self.assertRaises(OcrUnavailable) as cm:
            slide_ocr.ensure_helper(runner=runner)
        self.assertEqual(cm.exception.reason, "no_toolchain")
        self.assertEqual(len(runner.calls), 1)

    def test_no_toolchain_when_swiftc_is_missing(self):
        runner = Toolchain(swiftc_rc=1)
        with self.assertRaises(OcrUnavailable) as cm:
            slide_ocr.ensure_helper(runner=runner)
        self.assertEqual(cm.exception.reason, "no_toolchain")

    def test_compiles_once_then_reuses(self):
        runner = Toolchain()
        first = slide_ocr.ensure_helper(runner=runner)
        argvs = [c["argv"] for c in runner.calls]
        self.assertEqual(argvs[0], [slide_ocr.XCODE_SELECT, "-p"])
        self.assertEqual(argvs[1], [slide_ocr.XCRUN, "--find", "swiftc"])
        folder = os.path.dirname(first)
        self.assertEqual(argvs[2], [slide_ocr.XCRUN, "swiftc", "-swift-version", "5", "-O", "-module-cache-path",
                                    os.path.join(folder, "module-cache"), str(slide_ocr.SOURCE),
                                    "-o", os.path.join(folder, "magpie-ocr.partial")])
        self.assertEqual(len(argvs), 3)
        self.assertTrue(os.access(first, os.X_OK))
        self.assertFalse(os.path.exists(os.path.join(folder, "magpie-ocr.partial")))
        self.assertEqual(os.stat(folder).st_mode & 0o777, 0o700)
        again = slide_ocr.ensure_helper(runner=runner)
        self.assertEqual(again, first)
        self.assertEqual(len(runner.calls), 3)   # the second video builds nothing

    def test_a_changed_source_builds_a_new_copy(self):
        runner = Toolchain()
        first = slide_ocr.ensure_helper(runner=runner)
        other = os.path.join(self.dir, "other.swift")
        Path(other).write_text(slide_ocr.SOURCE.read_text() + "\n// changed\n")
        with mock.patch.object(slide_ocr, "SOURCE", Path(other)):
            second = slide_ocr.ensure_helper(runner=runner)
        self.assertNotEqual(os.path.dirname(first), os.path.dirname(second))
        self.assertEqual(len(runner.calls), 6)

    def test_compile_failure_is_compile_failed_and_leaves_no_binary(self):
        runner = Toolchain(compile_rc=1)
        with self.assertRaises(OcrUnavailable) as cm:
            slide_ocr.ensure_helper(runner=runner)
        self.assertEqual(cm.exception.reason, "compile_failed")
        helper = slide_ocr.helper_path(slide_ocr.SOURCE.read_bytes())
        self.assertFalse(helper.exists())
        self.assertFalse(helper.with_name("magpie-ocr.partial").exists())

    def test_compile_timeout_is_timeout(self):
        runner = Toolchain(compile_raises=tools.TimeoutExpired(["swiftc"], 300))
        with self.assertRaises(OcrUnavailable) as cm:
            slide_ocr.ensure_helper(runner=runner)
        self.assertEqual(cm.exception.reason, "timeout")

    def old_folder(self, key, days):
        old = Path(self.dir) / "tools" / ("slide-ocr-" + key)
        old.mkdir(parents=True)
        (old / "magpie-ocr").write_text("old")
        stamp = time.time() - days * 24 * 3600
        os.utime(str(old / "magpie-ocr"), (stamp, stamp))
        return old

    def test_old_key_folders_are_pruned_after_compile(self):
        old = self.old_folder("0000000000000000", 8)
        recent = self.old_folder("1111111111111111", 2)
        keep = Path(self.dir) / "tools" / "something-else"
        keep.mkdir()
        slide_ocr.ensure_helper(runner=Toolchain())
        self.assertFalse(old.exists())
        self.assertTrue(recent.exists())     # under a week old: a run on the older Magpie may use it
        self.assertTrue(keep.exists())

    def test_a_locked_old_folder_is_left_alone(self):
        old = self.old_folder("0000000000000000", 8)
        with open(str(old / ".lock"), "a") as held:
            fcntl.flock(held, fcntl.LOCK_EX)
            slide_ocr.ensure_helper(runner=Toolchain())
        self.assertTrue(old.exists())


class RunTests(Base):
    def reader(self, stdout="", rc=0, raises=None):
        self.seen = []

        def runner(argv, *, input=None, timeout=None, env=None, cwd=None):
            self.seen.append({"argv": list(argv), "input": input, "timeout": timeout})
            if raises:
                raise raises
            return completed(stdout, rc)
        return slide_ocr.VisionReader(runner=runner, ensure=lambda **kw: "/cache/magpie-ocr")

    def test_run_passes_names_on_stdin_and_parses(self):
        out = (FIX / "helper_output.ndjson").read_text()
        got = self.reader(out).read("/frames", NAMES)
        call = self.seen[0]
        self.assertEqual(call["argv"], ["/cache/magpie-ocr"])
        sent = json.loads(call["input"])
        self.assertEqual(sent, {"dir": "/frames", "frames": NAMES, "languages": ["pl-PL", "en-US"]})
        self.assertEqual(got["f_0001.jpg"][0].text, "Quarterly Results")
        self.assertIsNone(got["f_0008.jpg"])

    def test_timeout_scales_with_frames(self):
        self.assertEqual(slide_ocr.ocr_timeout(10), 620)
        self.assertEqual(slide_ocr.ocr_timeout(3000), 5400)
        names = ["f_%04d.jpg" % i for i in range(1, 11)]
        self.reader(ndjson(*({"name": n, "lines": []} for n in names))).read("/f", names)
        self.assertEqual(self.seen[0]["timeout"], 620)

    def test_nonzero_exit_is_run_failed(self):
        with self.assertRaises(OcrUnavailable) as cm:
            self.reader("", rc=2).read("/f", ["f_0001.jpg"])
        self.assertEqual(cm.exception.reason, "run_failed")
        self.assertEqual(len(self.seen), 1)   # nothing was read, so nothing to retry

    def test_timeout_is_timeout(self):
        with self.assertRaises(OcrUnavailable) as cm:
            self.reader(raises=tools.TimeoutExpired(["x"], 1)).read("/f", ["f_0001.jpg"])
        self.assertEqual(cm.exception.reason, "timeout")

    def test_garbage_stdout_is_bad_output(self):
        for out in ("", "not json", "[1, 2]", '{"frames": []}'):
            with self.subTest(out=out), self.assertRaises(OcrUnavailable) as cm:
                self.reader(out).read("/f", ["f_0001.jpg"])
            self.assertEqual(cm.exception.reason, "bad_output")

    def test_wrong_schema_is_bad_output(self):
        for schema in (2, "1", True, None):
            out = ndjson({"name": "f_0001.jpg", "lines": []}, header={"schema": schema})
            with self.subTest(schema=schema), self.assertRaises(OcrUnavailable) as cm:
                self.reader(out).read("/f", ["f_0001.jpg"])
            self.assertEqual(cm.exception.reason, "bad_output")

    def test_every_frame_errored_is_run_failed(self):
        out = ndjson({"name": "f_0001.jpg", "error": "unreadable"}, {"name": "f_0002.jpg", "error": "bad_name"})
        with self.assertRaises(OcrUnavailable) as cm:
            self.reader(out).read("/f", ["f_0001.jpg", "f_0002.jpg"])
        self.assertEqual(cm.exception.reason, "run_failed")

    def test_unasked_names_and_overlong_lines_are_dropped(self):
        good = {"text": "x" * 600, "confidence": 1.0, "box": [0.1, 0.1, 0.2, 0.05]}
        lines = [dict(good) for _ in range(201)]
        bad = [{"text": "conf", "confidence": 1.7, "box": [0, 0, 0.1, 0.1]},
               {"text": "nan", "confidence": float("nan"), "box": [0, 0, 0.1, 0.1]},
               {"text": "box", "confidence": 1.0, "box": [0, 0, 2.0, 0.1]},
               {"text": "short box", "confidence": 1.0, "box": [0, 0]},
               {"text": 5, "confidence": 1.0, "box": [0, 0, 0.1, 0.1]}]
        out = ndjson({"name": "f_0001.jpg", "lines": lines},
                     {"name": "f_0002.jpg", "lines": bad + [good]},
                     {"name": "f_0002.jpg", "lines": []},            # a second answer for a name: first wins
                     {"name": "f_9999.jpg", "lines": [good]},        # never asked for
                     {"name": "../etc.jpg", "lines": [good]})
        got = self.reader(out).read("/f", ["f_0001.jpg", "f_0002.jpg", "f_0003.jpg"])
        self.assertEqual(set(got), {"f_0001.jpg", "f_0002.jpg", "f_0003.jpg"})
        self.assertEqual(len(got["f_0001.jpg"]), 200)
        self.assertEqual(len(got["f_0001.jpg"][0].text), 500)
        self.assertEqual(len(got["f_0002.jpg"]), 1)
        self.assertIsNone(got["f_0003.jpg"])   # left out twice by the helper: missing
        self.assertEqual(json.loads(self.seen[1]["input"])["frames"], ["f_0003.jpg"])   # one retry, alone

    def scripted(self, *answers):
        """A reader whose helper runs answer in turn: (stdout, rc) or an exception."""
        self.seen = []
        queue = list(answers)

        def runner(argv, *, input=None, timeout=None, env=None, cwd=None):
            self.seen.append({"argv": list(argv), "input": input, "timeout": timeout})
            r = queue.pop(0)
            if isinstance(r, BaseException):
                raise r
            return completed(*r)
        return slide_ocr.VisionReader(runner=runner, ensure=lambda **kw: "/cache/magpie-ocr")

    def test_a_cut_short_run_keeps_its_frames_and_retries_only_the_rest(self):
        names = ["f_%04d.jpg" % i for i in range(1, 5)]
        line = {"text": "Words", "confidence": 1.0, "box": [0.1, 0.5, 0.3, 0.05]}
        partial = ndjson({"name": "f_0001.jpg", "lines": [line]}, {"name": "f_0002.jpg", "lines": [line]})
        partial += '{"name": "f_0003.jpg", "li'   # cut off mid-line
        reader = self.scripted(tools.TimeoutExpired(["x"], 1, output=partial.encode()),
                               (ndjson({"name": "f_0003.jpg", "lines": [line]}), 0))
        got = reader.read("/f", names)
        self.assertEqual(json.loads(self.seen[1]["input"])["frames"], ["f_0003.jpg", "f_0004.jpg"])
        self.assertEqual(self.seen[1]["timeout"], slide_ocr.ocr_timeout(2))
        self.assertEqual([n for n in names if got[n] is not None], ["f_0001.jpg", "f_0002.jpg", "f_0003.jpg"])
        self.assertIsNone(got["f_0004.jpg"])   # missing after its one retry
        self.assertEqual(len(self.seen), 2)

    def test_a_crash_after_some_frames_keeps_them(self):
        line = {"text": "Words", "confidence": 1.0, "box": [0.1, 0.5, 0.3, 0.05]}
        reader = self.scripted((ndjson({"name": "f_0001.jpg", "lines": [line]}), 134), ("", 134))
        got = reader.read("/f", ["f_0001.jpg", "f_0002.jpg"])
        self.assertIsNotNone(got["f_0001.jpg"])
        self.assertIsNone(got["f_0002.jpg"])

    def test_errored_frames_get_one_retry_of_their_own(self):
        names = ["f_%04d.jpg" % i for i in range(1, 11)]
        line = {"text": "Words", "confidence": 1.0, "box": [0.1, 0.5, 0.3, 0.05]}
        cold = ndjson(*([{"name": names[0], "lines": [line]}]
                        + [{"name": n, "error": "unreadable", "detail": "vision failed"} for n in names[1:]]))
        warm = ndjson(*([{"name": n, "lines": [line]} for n in names[1:9]]
                        + [{"name": names[9], "error": "unreadable"}]))
        got = self.scripted((cold, 0), (warm, 0)).read("/f", names)
        self.assertEqual(json.loads(self.seen[1]["input"])["frames"], names[1:])
        self.assertEqual(sum(1 for v in got.values() if v is not None), 9)
        self.assertIsNone(got[names[9]])     # still failing after its retry: missing
        self.assertEqual(len(self.seen), 2)

    def test_fewer_than_half_read_after_the_retry_falls_back(self):
        names = ["f_%04d.jpg" % i for i in range(1, 11)]
        line = {"text": "Words", "confidence": 1.0, "box": [0.1, 0.5, 0.3, 0.05]}
        errors = [{"name": n, "error": "unreadable", "detail": "vision failed"} for n in names[4:]]
        out = ndjson(*([{"name": n, "lines": [line]} for n in names[:4]] + errors))
        with self.assertRaises(OcrUnavailable) as cm:
            self.scripted((out, 0), (ndjson(*errors), 0)).read("/f", names)
        self.assertEqual(cm.exception.reason, "run_failed")
        self.assertEqual(len(self.seen), 2)

    def test_exactly_half_read_is_kept(self):
        names = ["f_%04d.jpg" % i for i in range(1, 5)]
        line = {"text": "Words", "confidence": 1.0, "box": [0.1, 0.5, 0.3, 0.05]}
        errors = [{"name": n, "error": "unreadable"} for n in names[2:]]
        out = ndjson(*([{"name": n, "lines": [line]} for n in names[:2]] + errors))
        got = self.scripted((out, 0), (ndjson(*errors), 0)).read("/f", names)
        self.assertEqual([n for n in names if got[n] is None], names[2:])

    def test_a_timeout_before_any_frame_falls_back(self):
        reader = self.scripted(tools.TimeoutExpired(["x"], 1, output=b'{"schema": 1, "languages": []}\n'))
        with self.assertRaises(OcrUnavailable) as cm:
            reader.read("/f", ["f_0001.jpg", "f_0002.jpg"])
        self.assertEqual(cm.exception.reason, "timeout")
        self.assertEqual(len(self.seen), 1)


class SuiteSwitchTests(unittest.TestCase):
    def test_the_suite_runs_with_the_switch_off(self):
        # tests/__init__ sets it before any import, so no test (nor a CLI child) builds the helper
        self.assertEqual(os.environ.get(slide_ocr.SWITCH), "off")


class RecordTests(unittest.TestCase):
    def entries(self, rec=None):
        rec = rec or fixture_record()
        return {name: (title, text) for name, _, title, text in rec.slides}

    def test_low_confidence_and_specks_dropped(self):
        title, text = self.entries()["f_0001.jpg"]
        self.assertNotIn("xq noise", text)          # 0.3
        self.assertIn("Kept at half", text)         # 0.5
        self.assertNotIn("speck line", text)        # h 0.005

    def test_chrome_removed_and_listed_once(self):
        rec = fixture_record()
        self.assertEqual(rec.chrome, ["SPEC MAP", "Endpoints", "@speaker_handle"])
        for title, text in self.entries(rec).values():
            self.assertNotIn("speaker_handle", title + text)
            self.assertNotIn("SPEC MAP", title + text)

    def test_no_chrome_below_five_frames(self):
        read = fixture_read()
        few = FRAMES[:4]
        rec = slide_ocr.build_record(few, {n: read[n] for n, _ in few}, max_chars=2000)
        self.assertEqual(rec.chrome, [])
        self.assertIn("@speaker_handle", self.entries(rec)["f_0001.jpg"][1])

    def test_title_is_largest_line_in_top_30_percent(self):
        e = self.entries()
        self.assertEqual(e["f_0001.jpg"][0], "Quarterly Results")
        self.assertEqual(e["f_0003.jpg"][0], "")          # nothing in the top zone
        self.assertEqual(e["f_0011.jpg"][0], "")          # a big line at y = 0.4 is not the title
        self.assertIn("Not A Title", e["f_0009.jpg"][1])  # nor one at y = 0.35

    def test_one_size_slide_titles_first_line_only(self):
        title, text = self.entries()["f_0009.jpg"]
        self.assertEqual(title, "Agenda item one")
        self.assertTrue(text.startswith("Agenda item two | Agenda item three | Agenda item four"))

    def test_two_columns_read_left_then_right(self):
        self.assertEqual(self.entries()["f_0002.jpg"], ("Two Columns", "Left one | Left two | Right one | Right two"))

    def test_speaker_frame_is_blank_not_missing(self):
        rec = fixture_record()
        self.assertEqual(rec.blank, ["f_0004.jpg"])
        self.assertNotIn("f_0004.jpg", rec.missing)
        self.assertNotIn("f_0004.jpg", self.entries(rec))

    def test_errored_frame_is_missing(self):
        rec = fixture_record()
        self.assertEqual(rec.missing, ["f_0008.jpg"])
        self.assertNotIn("f_0008.jpg", self.entries(rec))

    def test_identical_consecutive_frames_collapse_to_first_time(self):
        rec = fixture_record()
        self.assertEqual(rec.repeats, {"f_0006.jpg": "f_0005.jpg", "f_0007.jpg": "f_0005.jpg"})
        got = [(n, t) for n, t, _, _ in rec.slides if n in ("f_0005.jpg", "f_0006.jpg", "f_0007.jpg")]
        self.assertEqual(got, [("f_0005.jpg", 40.0)])

    def test_repeat_after_other_content_is_a_new_entry(self):
        e = self.entries()
        self.assertEqual(e["f_0010.jpg"], e["f_0005.jpg"])
        self.assertNotIn("f_0010.jpg", fixture_record().repeats)

    def test_a_blank_frame_between_breaks_a_repeat(self):
        line = OcrLine("Same words here", 1.0, 0.1, 0.5, 0.5, 0.05)
        read = {"f_0001.jpg": [line], "f_0002.jpg": [], "f_0003.jpg": [line]}
        rec = slide_ocr.build_record([(n, float(i)) for i, n in enumerate(read)], read, max_chars=2000)
        self.assertEqual([s[0] for s in rec.slides], ["f_0001.jpg", "f_0003.jpg"])
        self.assertEqual(rec.repeats, {})

    def test_look_prefers_diagram_like_then_sparse_then_blank_and_caps_at_48(self):
        rec = fixture_record()
        self.assertIn("f_0003.jpg", rec.look)           # diagram-like
        self.assertIn("f_0004.jpg", rec.look)           # blank
        self.assertNotIn("f_0012.jpg", rec.look)        # plenty of text
        self.assertIn("f_0008.jpg", rec.look)           # unread: the final call may open it itself
        L = OcrLine
        diagram = [L("Box", 1.0, 0.05 + 0.13 * (i % 6), 0.1 + 0.15 * (i // 2), 0.1, 0.04) for i in range(7)]
        read, frames = {}, []
        for i in range(70):
            name = "f_%04d.jpg" % (i + 1)
            frames.append((name, float(i)))
            if i < 30:
                read[name] = [ln._replace(text=word(i, j)) for j, ln in enumerate(diagram)]
            elif i < 60:
                read[name] = [L(word(i, 0), 1.0, 0.1, 0.5, 0.4, 0.05)]
            else:
                read[name] = []
        rec = slide_ocr.build_record(frames, read, max_chars=2000)
        self.assertEqual(len(rec.look), frames_mod.LOOK_FRAMES)
        idx = sorted(int(n[2:6]) - 1 for n in rec.look)
        self.assertEqual(sum(1 for i in idx if i < 30), 30)
        self.assertEqual(sum(1 for i in idx if 30 <= i < 60), 18)
        self.assertEqual(sum(1 for i in idx if i >= 60), 0)
        self.assertEqual(rec.look, sorted(rec.look))     # in time order

    def test_look_puts_unread_first_and_counts_a_blank_run_once(self):
        L = OcrLine
        read, frames = {}, []
        for i in range(80):
            name = "f_%04d.jpg" % (i + 1)
            frames.append((name, float(i)))
            if i < 10:
                read[name] = None                                   # unread
            elif i < 70:
                read[name] = [L(word(i, 0), 1.0, 0.1, 0.5, 0.4, 0.05)]
            else:
                read[name] = []                                     # one run of ten blank pictures
        rec = slide_ocr.build_record(frames, read, max_chars=2000)
        self.assertEqual(len(rec.look), frames_mod.LOOK_FRAMES)
        self.assertTrue(set("f_%04d.jpg" % (i + 1) for i in range(10)) <= set(rec.look))
        self.assertEqual(len(rec.blank), 10)
        few = {n: [] for n, _ in frames[:6]}
        few.update({frames[2][0]: [L("Words on it", 1.0, 0.1, 0.5, 0.4, 0.05)]})
        rec = slide_ocr.build_record(frames[:6], few, max_chars=2000)
        self.assertEqual(rec.look, ["f_0001.jpg", "f_0003.jpg", "f_0004.jpg"])   # each blank run by its first

    def test_look_skips_repeats(self):
        rec = fixture_record()
        self.assertIn("f_0005.jpg", rec.look)
        self.assertNotIn("f_0006.jpg", rec.look)
        self.assertNotIn("f_0007.jpg", rec.look)

    def test_text_capped_at_max_chars(self):
        lines = [OcrLine("word %d " % i * 10, 1.0, 0.1, 0.35 + i * 0.05, 0.5, 0.04) for i in range(10)]
        rec = slide_ocr.build_record([("f_0001.jpg", 0.0)], {"f_0001.jpg": lines}, max_chars=50)
        self.assertEqual(len(rec.slides[0][3]), 50)

    def test_constants_pinned(self):
        s = slide_ocr
        self.assertEqual((s.OCR_LANGUAGES, s.OCR_TIMEOUT_BASE, s.OCR_TIMEOUT_PER_FRAME, s.OCR_TIMEOUT_MAX),
                         (("pl-PL", "en-US"), 600, 2, 5400))
        self.assertEqual(s.OCR_MIN_READ_SHARE, 0.5)
        self.assertEqual((s.OCR_MAX_LINES, s.OCR_MAX_LINE_CHARS, s.COMPILE_TIMEOUT), (200, 500, 300))
        self.assertEqual((s.OCR_MIN_CONFIDENCE, s.OCR_MIN_HEIGHT, s.OCR_MIN_CHARS, s.OCR_TITLE_ZONE),
                         (0.4, 0.008, 6, 0.3))
        self.assertEqual((s.TITLE_SIZE_SHARE, s.TITLE_MAX_LINES, s.TITLE_MAX_CHARS), (0.85, 3, 300))
        self.assertEqual((s.CHROME_MIN_FRAMES, s.CHROME_SHARE, s.CHROME_LISTED_MAX), (5, 0.4, 20))
        self.assertEqual((s.CHROME_CANDIDATE_SHARE, s.CHROME_FUZZY_RATIO, s.REPEAT_RATIO), (0.1, 0.85, 0.85))
        self.assertEqual(s.PRUNE_AFTER_SECONDS, 7 * 24 * 3600)
        self.assertEqual((s.DIAGRAM_MIN_LINES, s.DIAGRAM_MAX_MEDIAN_CHARS, s.DIAGRAM_MIN_SPREAD_X,
                          s.DIAGRAM_MIN_SPREAD_Y, s.SPARSE_MAX_CHARS), (6, 25, 0.5, 0.4, 60))
        self.assertEqual(frames_mod.LOOK_FRAMES, 48)


class FuzzyTests(unittest.TestCase):
    """OCR reads the same words slightly differently from picture to picture."""

    def frames(self, n):
        return [("f_%04d.jpg" % (i + 1), float(i)) for i in range(n)]

    def test_handle_variants_are_one_chrome_line(self):
        L = OcrLine
        variants = ["X @jpschroeder", "\u00d7 @jpschroeder", "X @ipschroeder", "@jpschroeder",
                    "\u00d7 @ipschroeder", "x @jpschroeder", "X @jpschroeder"]
        read = {}
        for i, (name, _) in enumerate(self.frames(10)):
            lines = [L("Slide number %d words" % i, 1.0, 0.1, 0.5, 0.6, 0.05)]
            if i < 7:
                lines.append(L(variants[i], 1.0, 0.02, 0.94, 0.15, 0.03))
            read[name] = lines
        rec = slide_ocr.build_record(self.frames(10), read, max_chars=2000)
        self.assertEqual(rec.chrome, ["X @jpschroeder"])
        for _, _, title, text in rec.slides:
            self.assertNotIn("schroeder", title + text)
        self.assertEqual(slide_ocr.norm("\u00d7 @jpschroeder"), "jpschroeder")
        self.assertEqual(slide_ocr.norm("X @jpschroeder"), "jpschroeder")

    def test_similar_dated_lines_are_not_chrome(self):
        L = OcrLine
        read = {}
        for i, (name, _) in enumerate(self.frames(10)):
            lines = [L("Distinct slide %d" % i, 1.0, 0.1, 0.5, 0.6, 0.05)]
            if i < 3:
                lines.append(L("q1 2023", 1.0, 0.8, 0.9, 0.1, 0.03))
            elif i < 6:
                lines.append(L("q2 2023", 1.0, 0.8, 0.9, 0.1, 0.03))
            read[name] = lines
        rec = slide_ocr.build_record(self.frames(10), read, max_chars=2000)
        self.assertEqual(rec.chrome, [])
        self.assertIn("q1 2023", rec.slides[0][3])

    def slide(self, title, *body):
        L = OcrLine
        return ([L(title, 1.0, 0.1, 0.05, 0.6, 0.1)]
                + [L(text, 1.0, 0.1, 0.4 + 0.08 * i, 0.6, 0.04) for i, text in enumerate(body)])

    def test_a_one_character_ocr_slip_collapses(self):
        read = {"f_0001.jpg": self.slide("Agents should be portable", "Endpoints and hooks", "Thread state"),
                "f_0002.jpg": self.slide("Agents should be portable", "Endooints and hooks", "Thread state")}
        rec = slide_ocr.build_record(self.frames(2), read, max_chars=2000)
        self.assertEqual(rec.repeats, {"f_0002.jpg": "f_0001.jpg"})
        self.assertEqual(rec.slides[0][3], "Endpoints and hooks | Thread state")   # the first picture's words

    def test_a_changed_number_does_not_collapse(self):
        read = {"f_0001.jpg": self.slide("Results for Q1", "Revenue grew 12%"),
                "f_0002.jpg": self.slide("Results for Q2", "Revenue grew 12%")}
        self.assertEqual(slide_ocr.build_record(self.frames(2), read, max_chars=2000).repeats, {})

    def test_a_build_adding_a_bullet_does_not_collapse(self):
        read = {"f_0001.jpg": self.slide("Five rules", "One", "Two"),
                "f_0002.jpg": self.slide("Five rules", "One", "Two", "Three")}
        rec = slide_ocr.build_record(self.frames(2), read, max_chars=2000)
        self.assertEqual(rec.repeats, {})
        self.assertEqual(len(rec.slides), 2)


class SwiftSourceTests(unittest.TestCase):
    def test_helper_imports_only_foundation_and_vision_and_writes_nothing(self):
        src = slide_ocr.SOURCE.read_text()
        imports = [ln for ln in src.splitlines() if ln.startswith("import ")]
        self.assertEqual(imports, ["import Foundation", "import Vision"])
        for banned in ("URLSession", "import Network", "createFile", "write(to", "ProcessInfo"):
            self.assertNotIn(banned, src)


@unittest.skipUnless(os.environ.get("MAGPIE_REAL_OCR_TEST") == "1" and os.path.exists("/usr/bin/xcrun"),
                     "real Vision: set MAGPIE_REAL_OCR_TEST=1 (never in the gate)")
class RealVisionTests(unittest.TestCase):
    def test_reads_title_and_blank_frame(self):
        d = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, d, True)
        frames_dir = os.path.join(d, "frames")
        os.makedirs(frames_dir)
        shutil.copy(str(FIX / "slide_title.jpg"), os.path.join(frames_dir, "f_0001.jpg"))
        shutil.copy(str(FIX / "blank.jpg"), os.path.join(frames_dir, "f_0002.jpg"))
        with mock.patch.dict(os.environ, {"MAGPIE_SETTINGS": os.path.join(d, "settings.json")}):
            os.environ.pop(slide_ocr.SWITCH, None)
            got = slide_ocr.VisionReader().read(frames_dir, ["f_0001.jpg", "f_0002.jpg"])
        rec = slide_ocr.build_record([("f_0001.jpg", 0.0), ("f_0002.jpg", 3.0)], got, max_chars=2000)
        self.assertEqual(len(rec.slides), 1)
        _, _, title, text = rec.slides[0]
        self.assertIn("Quarterly Results", title)
        self.assertIn("Zażółć", text)
        self.assertEqual(rec.blank, ["f_0002.jpg"])


if __name__ == "__main__":
    unittest.main()
