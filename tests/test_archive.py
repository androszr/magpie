import errno
import fcntl
import json
import os
import signal
from pathlib import Path
from unittest import mock

from magpie import archive, kb, kb_index
from tests.kbhelp import IndexCase


class ArchiveBase(IndexCase):
    def family(self, stem, frames=("a.jpg", "b.jpg"), source=False, extra=None):
        notes = Path(self.kb, "notes")
        files = {stem + ".md": "# %s\n" % stem, stem + ".transcript.md": "transcript " + stem}
        if source:
            files[stem + ".source.md"] = "source " + stem
        if extra:
            files[stem + extra] = "extra"
        for n, t in files.items():
            (notes / n).write_text(t)
        if frames:
            (notes / (stem + "-frames")).mkdir()
            for f in frames:
                (notes / (stem + "-frames") / f).write_bytes(b"\xff\xd8" + f.encode())
        return notes

    def snapshot(self, root):
        out = {}
        for dp, dns, fns in os.walk(str(root)):
            for f in fns:
                p = Path(dp, f)
                out[str(p.relative_to(root))] = p.read_bytes()
        return out

    def tree(self):
        return {k: v for k, v in self.snapshot(Path(self.kb)).items() if k != kb_index.LOCK_NAME}


class ArchiveTests(ArchiveBase):
    def test_video_family_moves_whole(self):
        notes = self.family("2026-01-01-a")
        before = self.snapshot(notes)
        r = archive.archive_note(self.kb, notes / "2026-01-01-a.md")
        self.assertEqual((r.status, r.reason), ("archived", "none"))
        self.assertEqual(r.folder, Path(self.kb, "archive", "2026-01-01-a"))
        self.assertEqual(os.listdir(str(notes)), [])
        moved = {k: v for k, v in self.snapshot(r.folder).items() if not k.startswith(".")}
        self.assertEqual(moved, before)

    def test_article_family_with_source(self):
        notes = self.family("2026-01-01-b", frames=(), source=True)
        r = archive.archive_note(self.kb, notes / "2026-01-01-b.md")
        self.assertEqual(r.status, "archived")
        self.assertTrue((r.folder / "2026-01-01-b.source.md").is_file())
        self.assertEqual(os.listdir(str(notes)), [])

    def test_neighbour_with_same_prefix_untouched(self):
        notes = self.family("2026-01-01-a")
        self.family("2026-01-01-a-2")
        before = self.snapshot(notes)
        archive.archive_note(self.kb, notes / "2026-01-01-a.md")
        left = {k: v for k, v in self.snapshot(notes).items()}
        self.assertEqual(left, {k: v for k, v in before.items() if k.startswith("2026-01-01-a-2")})

    def test_hand_named_other_note_stays(self):
        notes = Path(self.kb, "notes")
        (notes / "x.md").write_text("x")
        (notes / "x.other.md").write_text("other")
        archive.archive_note(self.kb, notes / "x.md")
        self.assertEqual(os.listdir(str(notes)), ["x.other.md"])

    def test_dotted_neighbour_note_keeps_its_own_files(self):
        notes = Path(self.kb, "notes")
        for n in ("x.md", "x.transcript.md", "x.y.md", "x.y.transcript.md", "x.y.source.md"):
            (notes / n).write_text(n)
        (notes / "x.y-frames").mkdir()
        (notes / "x.y-frames" / "f.jpg").write_bytes(b"1")
        r = archive.archive_note(self.kb, notes / "x.md")
        self.assertEqual(sorted(r.moved), ["x.md", "x.transcript.md"])
        self.assertEqual(sorted(os.listdir(str(notes))),
                         ["x.y-frames", "x.y.md", "x.y.source.md", "x.y.transcript.md"])

    def test_future_sidecar_moves(self):
        notes = self.family("2026-01-01-a", frames=(), extra=".info.json")
        r = archive.archive_note(self.kb, notes / "2026-01-01-a.md")
        self.assertIn("2026-01-01-a.info.json", r.moved)

    def test_existing_folder_never_touched(self):
        notes = self.family("2026-01-01-a")
        old = Path(self.kb, "archive", "2026-01-01-a")
        old.mkdir(parents=True)
        (old / "keep.txt").write_text("old")
        mt = os.stat(str(old / "keep.txt")).st_mtime_ns
        r = archive.archive_note(self.kb, notes / "2026-01-01-a.md")
        self.assertEqual(r.folder, Path(self.kb, "archive", "2026-01-01-a-2"))
        self.assertEqual((old / "keep.txt").read_text(), "old")
        self.assertEqual(os.stat(str(old / "keep.txt")).st_mtime_ns, mt)
        self.assertEqual(os.listdir(str(old)), ["keep.txt"])

    def test_kept_note_untouched(self):
        notes = self.family("2026-01-01-a")
        self.family("2026-01-01-k", frames=())
        keep = notes / "2026-01-01-k.md"
        mt, data = os.stat(str(keep)).st_mtime_ns, keep.read_bytes()
        r = archive.archive_note(self.kb, notes / "2026-01-01-a.md", keep=keep)
        self.assertEqual(r.status, "archived")
        self.assertEqual((os.stat(str(keep)).st_mtime_ns, keep.read_bytes()), (mt, data))

    def test_refusals_change_nothing(self):
        notes = self.family("2026-01-01-a")
        Path(self.kb, "baseline.md").write_text("b")
        outside = Path(self.tmp.name, "out.md")
        outside.write_text("o")
        before = self.tree()
        cases = [(notes / "nope.md", None, "no_such_note"),
                 (notes / "2026-01-01-a.transcript.md", None, "not_a_note"),
                 (Path(self.kb, "baseline.md"), None, "not_a_note"),
                 (outside, None, "not_a_note"),
                 (notes / "2026-01-01-a.md", notes / "2026-01-01-a.md", "same_note")]
        for note, keep, reason in cases:
            r = archive.archive_note(self.kb, note, keep)
            self.assertEqual((r.status, r.reason), ("refused", reason))
        self.assertEqual(self.tree(), before)
        self.assertFalse(Path(self.kb, "archive").exists())

    def test_failed_move_puts_everything_back(self):
        notes = self.family("2026-01-01-a")
        before = self.tree()
        real, calls = os.rename, []

        def fake(src, dst):
            calls.append(src)
            if len(calls) == 3:
                raise OSError(errno.EXDEV, "cross-device")
            real(src, dst)
        with mock.patch.object(archive, "_rename", fake):
            r = archive.archive_note(self.kb, notes / "2026-01-01-a.md")
        self.assertEqual((r.status, r.reason), ("failed", "move_failed"))
        self.assertEqual(self.tree(), before)
        self.assertFalse(Path(self.kb, "archive", "2026-01-01-a").exists())

    def test_partly_moved_reports_where_each_name_is(self):
        notes = self.family("2026-01-01-a")
        names = {p.name for p in kb.note_family(notes, "2026-01-01-a")}
        real, calls = os.rename, []
        first = str(notes / "2026-01-01-a.md")

        def fake(src, dst):
            calls.append(src)
            if len(calls) == 3 or src.endswith("2026-01-01-a.md") and len(calls) > 3:
                raise OSError(errno.EIO, "io")
            real(src, dst)
        with mock.patch.object(archive, "_rename", fake):
            r = archive.archive_note(self.kb, notes / "2026-01-01-a.md")
        self.assertEqual((r.status, r.reason), ("failed", "partly_moved"))
        self.assertEqual(set(r.moved) | set(r.left), names)
        self.assertFalse(set(r.moved) & set(r.left))
        self.assertEqual(set(r.moved), set(os.listdir(str(r.folder))) - {archive.MANIFEST})
        self.assertEqual(set(r.left), set(os.listdir(str(notes))))

    def test_signals_blocked_only_during_moves(self):
        notes = self.family("2026-01-01-a", frames=())
        seen = []
        real = os.rename

        def fake(src, dst):
            seen.append(signal.SIGTERM in signal.pthread_sigmask(signal.SIG_BLOCK, []))
            real(src, dst)
        with mock.patch.object(archive, "_rename", fake):
            archive.archive_note(self.kb, notes / "2026-01-01-a.md")
        self.assertTrue(seen and all(seen))
        self.assertNotIn(signal.SIGTERM, signal.pthread_sigmask(signal.SIG_BLOCK, []))

    def test_busy_lock(self):
        notes = self.family("2026-01-01-a")
        before = self.tree()
        fh = open(os.path.join(self.kb, kb_index.LOCK_NAME), "a")
        fcntl.flock(fh.fileno(), fcntl.LOCK_EX)
        self.addCleanup(fh.close)
        with mock.patch.object(kb_index, "LOCK_SECONDS", 0.1):
            r = archive.archive_note(self.kb, notes / "2026-01-01-a.md")
        self.assertEqual((r.status, r.reason), ("failed", "kb_busy"))
        fcntl.flock(fh.fileno(), fcntl.LOCK_UN)
        self.assertEqual({k: v for k, v in self.tree().items() if k != kb_index.LOCK_NAME}, 
                         {k: v for k, v in before.items() if k != kb_index.LOCK_NAME})

    def test_manifest_written_and_failure_is_a_warning(self):
        notes = self.family("2026-01-01-a")
        self.family("2026-01-01-k", frames=())
        r = archive.archive_note(self.kb, notes / "2026-01-01-a.md", keep=notes / "2026-01-01-k.md")
        m = json.loads((r.folder / archive.MANIFEST).read_text())
        self.assertEqual((m["schema"], m["kept"]), (1, "notes/2026-01-01-k.md"))
        self.assertIn("2026-01-01-a.md", m["items"])
        notes2 = self.family("2026-02-02-b", frames=())
        real_open = open

        def picky(path, *a, **k):
            if str(path).endswith(archive.MANIFEST):
                raise OSError("no")
            return real_open(path, *a, **k)
        with mock.patch("builtins.open", picky):
            r2 = archive.archive_note(self.kb, notes2 / "2026-02-02-b.md")
        self.assertEqual(r2.status, "archived")
        self.assertIn("manifest_not_written", r2.warnings)

    def test_render_note_frames_link_unchanged(self):
        from datetime import date
        v = kb.VideoBlock(observations=[("00:01", "f1.jpg", "x")], thumbs={"f1.jpg": "/tmp/f1.jpg"},
                          frames=[("00:01", "f1.jpg")])
        n = kb.Note(title="T", source="s", kind="video", ingested=date(2026, 1, 1),
                    topics=["automation"], summary="S", why_it_matters="W", video=v)
        text = kb.render_note(n, "2026-01-01-t")
        self.assertIn("![00:01](2026-01-01-t-frames/f1.jpg)", text)
