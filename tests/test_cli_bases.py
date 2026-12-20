"""`magpie kb ...` and `--base` on the knowledge-base commands, from the person's side."""
import functools
import io
import json
import os
import tempfile
import unittest
from datetime import date
from pathlib import Path
from unittest import mock

from magpie import article, bases, cli, ingest, topics
from magpie import settings as settings_mod
from tests.fakes import FakeClaude, FakeRunner, completed
from tests.kbhelp import add_note
from tests.test_article_ingest import Fetcher, no_tool_extract, page_of


def run(*argv):
    out, err = io.StringIO(), io.StringIO()
    code = cli.main(list(argv), out, err)
    return code, out.getvalue(), err.getvalue()


class CliBasesCase(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.dir = os.path.realpath(self.tmp.name)
        self.kb = os.path.join(self.dir, "K")
        self.settings = os.path.join(self.dir, "s.json")
        self.events = os.path.join(self.dir, "ev.jsonl")
        p = mock.patch.dict(os.environ, {"MAGPIE_SETTINGS": self.settings,
                                         "MAGPIE_INDEX_DIR": os.path.join(self.dir, "index"),
                                         "MAGPIE_ANALYTICS_LOG": self.events,
                                         "HOME": os.path.join(self.dir, "home")})
        p.start()
        self.addCleanup(p.stop)
        os.environ.pop("MAGPIE_FORCE_SCAN", None)
        os.makedirs(os.path.join(self.dir, "home"))
        Path(self.settings).write_text(json.dumps({"kb_dir": self.kb}))
        saved = dict(ingest.INGESTERS)
        self.addCleanup(lambda: (ingest.INGESTERS.clear(), ingest.INGESTERS.update(saved)))
        self.addCleanup(lambda: self.assertEqual(topics.active().id, topics.BUILTIN_ID))

    def raw(self):
        return json.loads(Path(self.settings).read_text())

    def tracked(self):
        if not os.path.exists(self.events):
            return []
        return [json.loads(l) for l in Path(self.events).read_text().splitlines() if l.strip()]

    def add_cooking(self):
        code, out, err = run("kb", "add", "Cooking", "--topic", "Recipes", "--topic", "Techniques",
                             "--about", "Cooking at home", "--json")
        self.assertEqual(code, 0, err)
        return json.loads(out)

    def cooking_note(self, title, **kw):
        b = bases.find(bases.load(settings_mod.load()[0])[0], "cooking")
        with topics.using(bases.profile(b)):
            return add_note(b.path, title, topics=("recipes",), **kw)

    def fake_claude(self, *responses):
        f = FakeClaude(*responses)
        p = mock.patch("magpie.ask.SubprocessClaude", return_value=f)
        p.start()
        self.addCleanup(p.stop)
        return f


class KbCommandTests(CliBasesCase):
    def test_kb_list_json_shape_without_any_base_added(self):
        before = Path(self.settings).read_bytes()
        code, out, _ = run("kb", "list", "--json")
        self.assertEqual(code, 0)
        d = json.loads(out)
        self.assertEqual(d["current"], "ai-corporate")
        self.assertEqual(len(d["bases"]), 1)
        b = d["bases"][0]
        self.assertEqual(set(b), {"id", "name", "path", "about", "topics", "builtin", "current", "exists"})
        self.assertEqual((b["id"], b["name"], b["path"], b["builtin"], b["current"], b["exists"]),
                         ("ai-corporate", "AI Corporate", self.kb, True, True, False))
        self.assertEqual(len(b["topics"]), 5)
        self.assertEqual(set(b["topics"][0]), {"slug", "name", "description"})
        self.assertEqual(Path(self.settings).read_bytes(), before)

    def test_kb_list_human_marks_the_current_base(self):
        self.add_cooking()
        code, out, _ = run("kb", "list")
        self.assertEqual(code, 0)
        lines = out.splitlines()
        self.assertEqual(len(lines), 2)
        self.assertTrue(lines[0].startswith("* "))
        self.assertIn("Cooking", lines[1])

    def test_kb_add_creates_the_folder_beside_and_keeps_kb_dir(self):
        b = self.add_cooking()
        self.assertEqual((b["id"], b["name"], b["current"], b["builtin"]), ("cooking", "Cooking", False, False))
        self.assertTrue(os.path.isdir(os.path.join(self.dir, "Cooking")))
        self.assertEqual(self.raw()["kb_dir"], self.kb)
        self.assertEqual(len(json.loads(run("kb", "list", "--json")[1])["bases"]), 2)
        ev = [e for e in self.tracked() if e["event"] == "kb_base_added"][-1]
        self.assertEqual(ev["outcome"], "ok")

    def test_kb_add_errors_exit_2_with_the_reason(self):
        self.add_cooking()
        for argv, reason in ((["kb", "add", "cooking"], "name_taken"),
                             (["kb", "add", "Inner", "--path", os.path.join(self.kb, "x")], "path_overlaps"),
                             (["kb", "add", "x" * 61], "bad_name"),
                             (["kb", "add", "Rel", "--path", "relative/dir"], "bad_path"),
                             (["kb", "add", "Dup", "--topic", "A", "--topic", "a"], "bad_topics")):
            code, out, err = run(*argv)
            self.assertEqual(code, 2, argv)
            self.assertIn("(%s)" % reason, err)

    def test_rename_edit_use_remove(self):
        self.add_cooking()
        code, out, _ = run("kb", "rename", "cooking", "Kitchen", "--json")
        self.assertEqual((code, json.loads(out)["name"]), (0, "Kitchen"))
        code, out, _ = run("kb", "edit", "cooking", "--about", "Food.", "--topic", "Baking", "--json")
        self.assertEqual(code, 0)
        self.assertEqual([t["slug"] for t in json.loads(out)["topics"]], ["baking"])
        code, out, _ = run("kb", "use", "Kitchen", "--json")
        self.assertEqual((code, json.loads(out)["current"]), (0, True))
        self.assertEqual(json.loads(run("kb", "list", "--json")[1])["current"], "cooking")
        code, out, _ = run("kb", "remove", "cooking", "--json")
        self.assertEqual(code, 0)
        self.assertTrue(os.path.isdir(os.path.join(self.dir, "Cooking")))
        self.assertEqual(json.loads(run("kb", "list", "--json")[1])["current"], "ai-corporate")

    def test_editing_topics_rebuilds_that_base_under_its_new_topics(self):
        self.add_cooking()
        self.cooking_note("Soup recipe slowly")
        code, _, err = run("kb", "edit", "cooking", "--topic", "Baking", "--topic", "Recipes")
        self.assertEqual(code, 0, err)
        cooking = Path(self.dir, "Cooking")
        self.assertTrue((cooking / "topics" / "baking.md").is_file())
        self.assertIn("Soup recipe slowly", (cooking / "topics" / "recipes.md").read_text())
        self.assertIn("Baking", (cooking / "index.md").read_text())

    def test_settings_set_kb_dir_gets_the_same_folder_checks(self):
        self.add_cooking()
        code, _, err = run("settings", "set", "kb_dir", os.path.join(self.dir, "cooking", "inner"))
        self.assertEqual(code, 2)
        self.assertIn("path_overlaps", err)
        code, _, err = run("settings", "set", "kb_dir", os.path.join(self.dir, "home"))
        self.assertEqual(code, 2)
        self.assertIn("bad_path", err)
        self.assertEqual(self.raw()["kb_dir"], self.kb)
        self.assertEqual(run("settings", "set", "kb_dir", os.path.join(self.dir, "K2"))[0], 0)

    def test_kb_flag_with_other_case_uses_that_base(self):
        self.add_cooking()
        self.cooking_note("Soup recipe slowly")
        code, out, _ = run("facets", "--kb", os.path.join(self.dir, "COOKING"), "--json")
        self.assertEqual(code, 0)
        self.assertEqual([t["slug"] for t in json.loads(out)["topics"]], ["recipes", "techniques"])

    def test_remove_ai_corporate_is_refused(self):
        code, _, err = run("kb", "remove", "ai-corporate")
        self.assertEqual(code, 2)
        self.assertIn("builtin_base", err)
        ev = [e for e in self.tracked() if e["event"] == "kb_base_changed"][-1]
        self.assertEqual((ev["action"], ev["outcome"], ev["builtin"]), ("remove", "builtin_base", True))

    def test_unknown_base_in_kb_commands_exit_2(self):
        for argv in (["kb", "use", "nope"], ["kb", "rename", "nope", "X"], ["kb", "remove", "nope"]):
            code, _, err = run(*argv)
            self.assertEqual(code, 2)
            self.assertIn("unknown_base", err)


class BaseFlagTests(CliBasesCase):
    def test_kb_and_base_together_is_a_usage_error(self):
        for cmd in (["search", "x"], ["list"], ["facets"], ["ask", "q"], ["reindex"], ["open"]):
            code, _, err = run(*cmd, "--kb", self.kb, "--base", "ai-corporate")
            self.assertEqual(code, 2, cmd)

    def test_unknown_base_on_other_commands_exit_2(self):
        code, _, err = run("search", "soup", "--base", "nope")
        self.assertEqual(code, 2)
        self.assertIn("no knowledge base named nope (unknown_base)", err)

    def test_ingest_unknown_base_json_result_is_failed_unknown_base(self):
        code, out, _ = run("ingest", "https://news.example/a", "--base", "nope", "--json")
        self.assertEqual(code, 1)
        last = json.loads(out.splitlines()[-1])
        self.assertEqual((last["status"], last["error"]), ("failed", "unknown_base"))

    def test_ingest_into_added_base_files_there_with_its_topics(self):
        self.add_cooking()
        reply = json.dumps({"title": "Slow soup", "summary": "A soup.", "why_it_matters": "Warm food.",
                            "key_points": ["one", "two", "three"], "topics": ["recipes", "automation"]})
        claude = FakeClaude(reply)
        ingest.register("article", functools.partial(
            article.ingest_article, fetcher=Fetcher(page_of("simple.html", "https://news.example/soup")),
            extractor=no_tool_extract, claude=claude, today=date(2026, 12, 19)))
        code, out, err = run("ingest", "https://news.example/soup", "--base", "Cooking", "--json")
        self.assertEqual(code, 0, out + err)
        result = json.loads(out.splitlines()[-1])
        cooking = os.path.join(self.dir, "Cooking")
        self.assertTrue(result["note_path"].startswith(cooking + os.sep))
        note = Path(result["note_path"]).read_text()
        self.assertIn("recipes", note)
        self.assertNotIn("automation", note.split("---")[1])
        self.assertTrue(Path(cooking, "topics", "recipes.md").is_file())
        self.assertFalse(Path(cooking, "topics", "automation.md").exists())
        self.assertFalse(os.path.exists(self.kb))
        prompt = claude.calls[0]["prompt"]
        self.assertIn("Cooking at home", prompt)
        self.assertNotIn("creating a new AI stack", prompt)
        ev = [e for e in self.tracked() if e["event"] == "ingest_finished"][-1]
        self.assertIs(ev["base_builtin"], False)

    def test_search_with_base_reads_only_that_base(self):
        self.add_cooking()
        add_note(self.kb, "Soup in the retail store")
        self.cooking_note("Soup recipe slowly")
        code, out, _ = run("search", "soup", "--base", "cooking", "--json")
        self.assertEqual(code, 0)
        titles = [r["title"] for r in json.loads(out)["results"]]
        self.assertEqual(titles, ["Soup recipe slowly"])
        code, out, _ = run("search", "soup", "--json")
        self.assertEqual([r["title"] for r in json.loads(out)["results"]], ["Soup in the retail store"])

    def test_list_and_facets_with_base_read_only_that_base(self):
        self.add_cooking()
        add_note(self.kb, "Soup in the retail store")
        self.cooking_note("Soup recipe slowly")
        code, out, _ = run("list", "--base", "cooking", "--json")
        self.assertEqual([r["title"] for r in json.loads(out)["results"]], ["Soup recipe slowly"])
        code, out, _ = run("facets", "--base", "cooking", "--json")
        self.assertEqual([t["slug"] for t in json.loads(out)["topics"]], ["recipes", "techniques"])

    def test_ask_with_base_cites_only_that_base(self):
        self.add_cooking()
        add_note(self.kb, "Soup in the retail store")
        self.cooking_note("Soup recipe slowly")
        claude = self.fake_claude(json.dumps({"paragraphs": [{"text": "Soup.", "sources": [1]}]}))
        code, out, _ = run("ask", "--base", "cooking", "--json", "--", "soup")
        self.assertEqual(code, 0)
        d = json.loads(out)
        cooking = os.path.join(self.dir, "Cooking")
        self.assertTrue(d["sources"])
        for s in d["sources"]:
            self.assertTrue(s["path"].startswith(cooking + os.sep), s["path"])
        self.assertNotIn("retail store", claude.calls[0]["prompt"])
        self.assertIn("Cooking at home", claude.calls[0]["prompt"])
        ev = [e for e in self.tracked() if e["event"] == "kb_asked"][-1]
        self.assertIs(ev["base_builtin"], False)

    def test_ask_without_base_uses_current_base(self):
        self.add_cooking()
        add_note(self.kb, "Soup in the retail store")
        self.cooking_note("Soup recipe slowly")
        self.assertEqual(run("kb", "use", "cooking")[0], 0)
        claude = self.fake_claude(json.dumps({"paragraphs": [{"text": "Soup.", "sources": [1]}]}))
        code, out, _ = run("ask", "--json", "--", "soup")
        self.assertEqual(code, 0)
        d = json.loads(out)
        self.assertEqual([s["title"] for s in d["sources"]], ["Soup recipe slowly"])

    def test_kb_path_of_a_listed_base_uses_its_profile(self):
        self.add_cooking()
        self.cooking_note("Soup recipe slowly")
        code, out, _ = run("facets", "--kb", os.path.join(self.dir, "Cooking"), "--json")
        self.assertEqual(code, 0)
        self.assertEqual([t["slug"] for t in json.loads(out)["topics"]], ["recipes", "techniques"])

    def test_terminal_for_an_added_base_writes_its_own_workspace(self):
        self.add_cooking()
        runner = FakeRunner(completed())
        with mock.patch.object(cli, "OPEN_RUNNER", runner), \
                mock.patch("magpie.toolpath.find_tool", return_value="/opt/bin/claude"):
            code, _, err = run("terminal", "--base", "cooking")
        self.assertEqual(code, 0, err)
        ws = Path(self.dir, "terminal-cooking")
        skill = (ws / ".claude" / "skills" / "magpie-kb" / "SKILL.md").read_text()
        self.assertIn("--base cooking", skill)
        self.assertIn("recipes", skill)
        settings = json.loads((ws / ".claude" / "settings.json").read_text())
        self.assertEqual(settings["permissions"]["additionalDirectories"], [os.path.join(self.dir, "Cooking")])
        self.assertFalse(Path(self.dir, "terminal").exists())

    def test_analytics_carry_no_name_path_or_about(self):
        self.add_cooking()
        run("kb", "rename", "cooking", "Kitchen")
        run("kb", "use", "cooking")
        run("kb", "add", "cooking stuff", "--path", os.path.join(self.kb, "in"))
        text = Path(self.events).read_text()
        for secret in ("Cooking", "Kitchen", "Recipes", "Cooking at home", self.dir, "cooking stuff"):
            self.assertNotIn(secret, text)
        added = [e for e in self.tracked() if e["event"] == "kb_base_added"]
        self.assertEqual([e["outcome"] for e in added], ["ok", "path_overlaps"])
        first = added[0]
        self.assertEqual((first["topics_count"], first["about_given"], first["path_default"],
                          first["folder_existed"], first["bases_count"]), (2, True, True, False, 2))


if __name__ == "__main__":
    unittest.main()
