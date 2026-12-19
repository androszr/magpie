import hashlib
import io
import json
import os
import unittest
from pathlib import Path
from unittest import mock

from magpie import cli, doctor, kb_index
from tests.kbhelp import IndexCase


def run(*argv):
    out, err = io.StringIO(), io.StringIO()
    code = cli.main(list(argv), out, err)
    return code, out.getvalue(), err.getvalue()


def snapshot(root):
    out = {}
    for dp, _, fs in os.walk(root):
        for f in fs:
            p = os.path.join(dp, f)
            out[p] = hashlib.sha1(Path(p).read_bytes()).hexdigest()
    return out


class LibraryCliTests(IndexCase):
    def setUp(self):
        super().setUp()
        self.a = self.note("Alpha on Acme", vendors=["Acme"], tools=["Cursor"], tags=["cost"],
                           summary="alpha words", day="2026-05-01", source="https://a.com/1")
        self.b = self.note("Beta on Acme", vendors=["Acme"], summary="beta words",
                           day="2026-06-01", source="https://a.com/2", baseline="confirms")
        self.c = self.note("Gamma solo", vendors=["Solo"], summary="gamma words",
                           day="2026-04-01", source="https://a.com/3", topics=["costs-and-invoices"])

    def test_search_json_shape_keeps_old_keys(self):
        code, out, _ = run("search", "alpha", "--kb", self.kb, "--json")
        d = json.loads(out)
        self.assertEqual(code, 0)
        self.assertEqual((d["terms"], d["backend"]), (["alpha"], "fts"))
        old = {"hits", "ingested", "kind", "line", "path", "score", "title", "topics"}
        new = {"summary", "source", "channel", "duration_seconds"}
        self.assertEqual(set(d["results"][0]), old | new)
        self.assertTrue(os.path.isabs(d["results"][0]["path"]))

    def test_search_exit_codes(self):
        self.assertEqual(run("search", "zzzznothing", "--kb", self.kb, "--json")[0], 1)
        self.assertEqual(run("search", "--kb", self.kb)[0], 2)
        self.assertEqual(run("search", "alpha", "--since", "yesterday", "--kb", self.kb)[0], 2)
        self.assertEqual(run("search", "alpha", "--baseline", "bogus", "--kb", self.kb)[0], 2)

    def test_search_filter_flags(self):
        code, out, _ = run("search", "words", "--vendor", "acme", "--kb", self.kb, "--json")
        self.assertEqual(sorted(r["title"] for r in json.loads(out)["results"]),
                         ["Alpha on Acme", "Beta on Acme"])
        code, out, _ = run("search", "words", "--vendor", "acme", "--since", "2026-05-15",
                           "--kb", self.kb, "--json")
        self.assertEqual([r["title"] for r in json.loads(out)["results"]], ["Beta on Acme"])

    def test_hostile_search_is_json_and_exit_1(self):
        code, out, _ = run("search", '" OR NEAR( * -x:', "--kb", self.kb, "--json")
        self.assertEqual((code, json.loads(out)["results"]), (1, []))

    def test_related_json(self):
        code, out, _ = run("related", Path(self.a).name, "--kb", self.kb, "--json")
        d = json.loads(out)
        self.assertEqual(code, 0)
        self.assertEqual([r["title"] for r in d["results"]], ["Beta on Acme"])
        self.assertEqual(sorted(d["results"][0]), ["duplicate", "path", "score", "shared", "title"])
        self.assertEqual(d["results"][0]["shared"], ["vendor:Acme"])

    def test_related_exit_codes(self):
        self.assertEqual(run("related", "nope.md", "--kb", self.kb)[0], 2)
        self.assertEqual(run("related", Path(self.c).name, "--kb", self.kb)[0], 1)
        with mock.patch.dict(os.environ, {"MAGPIE_FORCE_SCAN": "1"}):
            code, out, _ = run("related", Path(self.a).name, "--kb", self.kb, "--json")
        self.assertEqual((code, json.loads(out)), (1, {"error": "index_unavailable"}))

    def test_list_shape_and_order(self):
        code, out, _ = run("list", "--kb", self.kb, "--json")
        d = json.loads(out)
        self.assertEqual((code, d["backend"], d["total"]), (0, "fts", 3))
        self.assertEqual([r["title"] for r in d["results"]],
                         ["Beta on Acme", "Alpha on Acme", "Gamma solo"])
        old = {"title", "path", "ingested", "kind", "summary", "topics", "vendors", "models", "tools",
               "tags", "baseline"}
        self.assertEqual(set(d["results"][0]), old | {"source", "channel", "duration_seconds"})
        code, out, _ = run("list", "--kb", self.kb, "--json", "--limit", "1", "--offset", "1",
                           "--tool", "cursor")
        d = json.loads(out)
        self.assertEqual((d["total"], [r["title"] for r in d["results"]]), (1, []))

    def titles(self, *argv):
        code, out, _ = run(*argv, "--kb", self.kb, "--json")
        return code, [r["title"] for r in json.loads(out)["results"]]

    def test_list_repeated_flag_is_or_within_and_across(self):
        _, t = self.titles("list", "--topic", "automation", "--topic", "costs-and-invoices")
        self.assertEqual(sorted(t), ["Alpha on Acme", "Beta on Acme", "Gamma solo"])
        _, t = self.titles("list", "--vendor", "Acme", "--vendor", "Solo", "--tag", "cost")
        self.assertEqual(t, ["Alpha on Acme"])
        _, t = self.titles("list", "--topic", "automation", "--topic", "costs-and-invoices",
                           "--vendor", "Solo")
        self.assertEqual(t, ["Gamma solo"])

    def test_search_repeated_flag_is_or_within_and_across(self):
        _, t = self.titles("search", "words", "--topic", "automation", "--topic", "costs-and-invoices")
        self.assertEqual(sorted(t), ["Alpha on Acme", "Beta on Acme", "Gamma solo"])
        _, t = self.titles("search", "words", "--tool", "cursor", "--tool", "nothing", "--vendor", "Acme")
        self.assertEqual(t, ["Alpha on Acme"])

    def test_multi_value_and_sort_under_forced_scan(self):
        with mock.patch.dict(os.environ, {"MAGPIE_FORCE_SCAN": "1"}):
            _, t = self.titles("list", "--vendor", "Acme", "--vendor", "Solo", "--sort", "title")
            _, s = self.titles("search", "words", "--vendor", "Acme", "--vendor", "Solo")
            _, a = self.titles("search", "words", "--topic", "automation", "--topic", "costs-and-invoices",
                               "--vendor", "Solo")
        self.assertEqual(t, ["Alpha on Acme", "Beta on Acme", "Gamma solo"])
        self.assertEqual(sorted(s), t)
        self.assertEqual(a, ["Gamma solo"])

    def test_single_flag_unchanged(self):
        self.assertEqual(self.titles("list", "--tool", "cursor")[1], ["Alpha on Acme"])
        self.assertEqual(self.titles("search", "words", "--tool", "cursor")[1], ["Alpha on Acme"])

    def test_list_sort_orders(self):
        self.note("Delta long", day="2026-03-01", source="https://a.com/4",
                  extra={"channel": "Chan", "duration": "17:31", "duration_seconds": "1051"})
        self.note("Echo longer", day="2026-02-01", source="https://a.com/5",
                  extra={"duration": "1:02:12"})
        self.note("Foxtrot longest", day="2026-01-01", source="https://a.com/6",
                  extra={"duration_seconds": "5375"})
        self.assertEqual(self.titles("list")[1][:3], ["Beta on Acme", "Alpha on Acme", "Gamma solo"])
        self.assertEqual(self.titles("list", "--sort", "oldest")[1][:2], ["Foxtrot longest", "Echo longer"])
        longest = self.titles("list", "--sort", "longest")[1]
        self.assertEqual(longest, ["Foxtrot longest", "Echo longer", "Delta long",
                                   "Beta on Acme", "Alpha on Acme", "Gamma solo"])
        self.note("beta lower", day="2026-06-02", source="https://a.com/7")
        self.note("\u0106ma", day="2026-06-03", source="https://a.com/8")
        titles = self.titles("list", "--sort", "title")[1]
        self.assertEqual([x for x in titles if x in ("Alpha on Acme", "beta lower", "\u0106ma")],
                         ["Alpha on Acme", "beta lower", "\u0106ma"])

    def test_list_sort_pages_after_sorting(self):
        code, t = self.titles("list", "--sort", "title", "--limit", "1", "--offset", "1")
        self.assertEqual((code, t), (0, ["Beta on Acme"]))

    def test_bad_sort_is_usage_error(self):
        self.assertEqual(run("list", "--sort", "sideways", "--kb", self.kb)[0], 2)

    def test_bad_baseline_value_in_repeat_is_usage_error(self):
        self.assertEqual(run("list", "--baseline", "confirms", "--baseline", "bogus", "--kb", self.kb)[0], 2)

    def test_list_rows_carry_source_channel_duration(self):
        self.note("Video one", day="2026-06-05", source="https://youtu.be/x", kind="video",
                  extra={"channel": "Chan", "duration": "1:02:12", "duration_seconds": "3732"})
        _, out, _ = run("list", "--kb", self.kb, "--json")
        rows = {r["title"]: r for r in json.loads(out)["results"]}
        v, a = rows["Video one"], rows["Alpha on Acme"]
        self.assertEqual((v["channel"], v["duration_seconds"], v["source"]),
                         ("Chan", 3732, "https://youtu.be/x"))
        self.assertEqual((a["channel"], a["duration_seconds"], a["source"]), ("", 0, "https://a.com/1"))

    def test_search_rows_carry_summary_and_extras(self):
        self.note("Video two", day="2026-06-05", source="https://youtu.be/y", kind="video",
                  summary="spoken words", extra={"channel": "Chan", "duration_seconds": "60"})
        for env in ({}, {"MAGPIE_FORCE_SCAN": "1"}):
            with mock.patch.dict(os.environ, env):
                _, out, _ = run("search", "spoken", "--kb", self.kb, "--json")
            r = json.loads(out)["results"][0]
            self.assertEqual((r["channel"], r["duration_seconds"], r["source"], r["summary"]),
                             ("Chan", 60, "https://youtu.be/y", "spoken words"))

    def test_browsed_event_counts_values_and_sort(self):
        run("list", "--vendor", "Acme", "--vendor", "Solo", "--sort", "title", "--kb", self.kb, "--json")
        lines = Path(os.environ["MAGPIE_ANALYTICS_LOG"]).read_text(encoding="utf-8").splitlines()
        ev = [json.loads(x) for x in lines if '"kb_browsed"' in x][-1]
        props = ev.get("props", ev)
        self.assertEqual((props["values_count"], props["sort"], props["filters_count"]), (2, "title", 1))
        self.assertNotIn("Acme", json.dumps(ev))

    def test_facets_shape(self):
        code, out, _ = run("facets", "--kb", self.kb, "--json")
        d = json.loads(out)
        self.assertEqual((code, d["notes"], d["backend"]), (0, 3, "fts"))
        self.assertEqual(d["vendors"][0], {"name": "Acme", "count": 2})
        self.assertEqual(d["baseline"], [{"value": "confirms", "count": 1}])
        self.assertEqual(sorted(m["month"] for m in d["months"]), ["2026-04", "2026-05", "2026-06"])
        self.assertEqual(d["kinds"], [{"value": "article", "count": 3}])
        for key in ("topics", "kinds", "vendors", "models", "tools", "tags", "baseline", "months"):
            self.assertIn(key, d)

    def test_list_and_facets_under_forced_scan(self):
        with mock.patch.dict(os.environ, {"MAGPIE_FORCE_SCAN": "1"}):
            _, lout, _ = run("list", "--kb", self.kb, "--json")
            _, fout, _ = run("facets", "--kb", self.kb, "--json")
        self.assertEqual(json.loads(lout)["backend"], "scan")
        self.assertEqual(json.loads(lout)["total"], 3)
        f = json.loads(fout)
        self.assertEqual((f["backend"], f["vendors"][0]), ("scan", {"name": "Acme", "count": 2}))
        _, fts, _ = run("facets", "--kb", self.kb, "--json")
        g = json.loads(fts)
        g["backend"] = "scan"
        self.assertEqual(g, f)

    def test_reindex_full_reports_index(self):
        code, out, _ = run("reindex", "--kb", self.kb, "--json", "--full")
        d = json.loads(out)
        self.assertEqual(code, 0)
        self.assertEqual((d["index"]["backend"], d["index"]["notes"]), ("fts", 3))

    def test_entity_pages_for_two_notes_only(self):
        run("reindex", "--kb", self.kb)
        pages = sorted(os.listdir(os.path.join(self.kb, "entities")))
        self.assertEqual(pages, ["vendor-acme.md"])
        text = Path(self.kb, "entities", "vendor-acme.md").read_text(encoding="utf-8")
        self.assertIn("2 notes", text)
        self.assertIn("../notes/", text)
        self.assertIn("[Acme](entities/vendor-acme.md)", Path(self.kb, "entities.md").read_text(encoding="utf-8"))

    def test_text_on_entity_page_survives(self):
        run("reindex", "--kb", self.kb)
        page = Path(self.kb, "entities", "vendor-acme.md")
        page.write_text("My own line above.\n\n" + page.read_text(encoding="utf-8")
                        + "\nMy own line below.\n", encoding="utf-8")
        run("reindex", "--kb", self.kb)
        text = page.read_text(encoding="utf-8")
        self.assertIn("My own line above.", text)
        self.assertIn("My own line below.", text)

    def test_entity_page_of_a_vanished_fact_lists_nobody(self):
        run("reindex", "--kb", self.kb)
        os.unlink(self.a)
        os.unlink(self.b)
        run("reindex", "--kb", self.kb)
        text = Path(self.kb, "entities", "vendor-acme.md").read_text(encoding="utf-8")
        self.assertIn("0 notes", text)
        self.assertNotIn("../notes/", text)

    def test_second_reindex_changes_nothing(self):
        run("reindex", "--kb", self.kb)
        before = snapshot(self.kb)
        code, out, _ = run("reindex", "--kb", self.kb, "--json")
        self.assertEqual(json.loads(out)["changed"], [])
        self.assertEqual(snapshot(self.kb), before)

    def test_note_gains_exactly_one_related_block_after_topics(self):
        run("reindex", "--kb", self.kb)
        run("reindex", "--kb", self.kb)
        text = Path(self.a).read_text(encoding="utf-8")
        self.assertEqual(text.count("<!-- magpie:related:start"), 1)
        self.assertEqual(text.count("<!-- magpie:related:end -->"), 1)
        self.assertLess(text.index("magpie:topics:end"), text.index("magpie:related:start"))
        self.assertIn("shares Acme", text)
        self.assertIn("_None yet._", Path(self.c).read_text(encoding="utf-8"))

    def test_index_down_leaves_pages_and_warns(self):
        run("reindex", "--kb", self.kb)
        with mock.patch.dict(os.environ, {"MAGPIE_FORCE_SCAN": "1"}):
            code, out, _ = run("reindex", "--kb", self.kb, "--json")
        d = json.loads(out)
        self.assertIn("search_index_not_updated", d["warnings"])
        self.assertEqual(d["index"]["backend"], "scan")
        self.assertTrue(os.path.isfile(os.path.join(self.kb, "entities", "vendor-acme.md")))

    def test_doctor_reports_sqlite_fts5(self):
        code, out, _ = run("doctor", "--json")
        names = {t["name"]: t for t in json.loads(out)["tools"]}
        self.assertIn("sqlite-fts5", names)
        self.assertFalse(names["sqlite-fts5"]["required"])
        self.assertIn(names["sqlite-fts5"]["status"], ("found", "warn"))
        with mock.patch("magpie.kb_db.has_fts5", return_value=False):
            _, out2, _ = run("doctor", "--json")
        warn = {t["name"]: t for t in json.loads(out2)["tools"]}["sqlite-fts5"]
        self.assertEqual(warn["status"], "warn")


if __name__ == "__main__":
    unittest.main()
