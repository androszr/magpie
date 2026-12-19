import io
import json
import os
from pathlib import Path
from unittest import mock

from magpie import ask, cli, kb, kb_index
from tests.kbhelp import IndexCase

SRC = "https://www.uber.com/us/en/blog/agent-skills/"


class CliArchiveTests(IndexCase):
    def run_cli(self, *argv):
        out, err = io.StringIO(), io.StringIO()
        code = cli.main(list(argv), out, err)
        return code, out.getvalue(), err.getvalue()

    def pair(self):
        kept = self.note("Uber Evaluates Agent Skills", source=SRC, summary="kept words")
        other = self.note("Zebrafish Evals Skills", source=SRC, kind="video")
        notes = Path(self.kb, "notes")
        stem = Path(other).stem
        (notes / (stem + ".transcript.md")).write_text("zebrafish transcript")
        (notes / (stem + ".source.md")).write_text("zebrafish source")
        (notes / (stem + "-frames")).mkdir()
        (notes / (stem + "-frames") / "f1.jpg").write_bytes(b"\xff\xd8")
        self.run_cli("reindex", "--kb", self.kb)
        return str(kept), str(other), stem

    def test_success_archive_end_to_end(self):
        kept, other, stem = self.pair()
        code, out, _ = self.run_cli("related", kept, "--kb", self.kb, "--json")
        self.assertTrue(any(r["duplicate"] for r in json.loads(out)["results"]))
        code, out, err = self.run_cli("archive", "--kb", self.kb, "--keep", kept, "--json", "--", other)
        self.assertEqual(code, 0, err)
        res = json.loads(out)
        self.assertTrue(res["reindexed"])
        folder = Path(res["archived"])
        self.assertEqual(folder, Path(self.kb, "archive", stem).resolve())
        for n in (stem + ".md", stem + ".transcript.md", stem + ".source.md"):
            self.assertTrue((folder / n).is_file(), n)
        self.assertEqual((folder / (stem + "-frames") / "f1.jpg").read_bytes(), b"\xff\xd8")
        self.assertEqual(os.listdir(os.path.join(self.kb, "notes")), [Path(kept).name])
        _, out, _ = self.run_cli("list", "--kb", self.kb, "--json")
        listed = json.loads(out)
        self.assertEqual(listed["total"], 1)
        self.assertEqual(Path(listed["results"][0]["path"]).resolve(), Path(kept).resolve())
        code, out, _ = self.run_cli("related", kept, "--kb", self.kb, "--json")
        rows = json.loads(out)["results"] if out.strip() else []
        self.assertFalse(any(r.get("duplicate") for r in rows))
        _, out, _ = self.run_cli("search", "zebrafish", "--kb", self.kb, "--json")
        self.assertEqual(json.loads(out).get("results", []), [])
        pages = [Path(self.kb, "index.md")] + list(Path(self.kb, "topics").glob("*.md"))
        for p in pages:
            self.assertNotIn("Zebrafish", p.read_text())

    def test_refusals_json_and_exit_2(self):
        kept, other, _ = self.pair()
        for argv, reason in [(["--", str(Path(self.kb, "notes", "nope.md"))], "no_such_note"),
                             (["--", str(Path(other).with_suffix("")) + ".transcript.md"], "not_a_note"),
                             (["--keep", other, "--", other], "same_note")]:
            code, out, _ = self.run_cli("archive", "--kb", self.kb, "--json", *argv)
            self.assertEqual(code, 2)
            self.assertEqual(json.loads(out)["error"], reason)

    def test_reindex_failure_is_a_warning(self):
        kept, other, _ = self.pair()
        with mock.patch.object(kb_index, "rebuild_tracked", side_effect=OSError("x")):
            code, out, _ = self.run_cli("archive", "--kb", self.kb, "--keep", kept, "--json", "--", other)
        res = json.loads(out)
        self.assertEqual(code, 0)
        self.assertFalse(res["reindexed"])
        self.assertIn("reindex_failed", res["warnings"])
        self.assertFalse(Path(other).exists())

    def test_analytics_event_has_only_safe_props(self):
        kept, other, stem = self.pair()
        self.run_cli("archive", "--kb", self.kb, "--keep", kept, "--json", "--", other)
        with open(os.environ["MAGPIE_ANALYTICS_LOG"]) as fh:
            rows = [json.loads(l) for l in fh]
        ev = [r for r in rows if r["event"] == "kb_note_archived"]
        self.assertEqual(len(ev), 1)
        props = {k: v for k, v in ev[0].items()
                 if k not in ("ts", "event", "anon_id", "app", "app_version", "platform", "build")}
        self.assertEqual(set(props), {"outcome", "reason", "items_count", "had_frames", "reindexed"})
        blob = json.dumps(props)
        for bad in (self.kb, stem, "Zebrafish", ".md"):
            self.assertNotIn(bad, blob)
        self.assertEqual((props["outcome"], props["had_frames"]), ("archived", True))

    def test_ask_refuses_archive_paths(self):
        self.assertFalse(ask._allowed("archive/x/x.md"))
