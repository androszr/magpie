"""The knowledge-base registry: AI Corporate is the old folder, added bases live in the settings file."""
import hashlib
import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from magpie import bases, settings, topics


class BasesCase(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.dir = os.path.realpath(self.tmp.name)
        self.kb = os.path.join(self.dir, "K")
        self.path = os.path.join(self.dir, "s.json")
        p = mock.patch.dict(os.environ, {"MAGPIE_SETTINGS": self.path,
                                         "MAGPIE_INDEX_DIR": os.path.join(self.dir, "index"),
                                         "MAGPIE_ANALYTICS_LOG": os.path.join(self.dir, "ev.jsonl")})
        p.start()
        self.addCleanup(p.stop)
        self.write({"kb_dir": self.kb})

    def write(self, data):
        Path(self.path).write_text(json.dumps(data), encoding="utf-8")

    def raw(self):
        return json.loads(Path(self.path).read_text(encoding="utf-8"))

    def digest(self):
        return hashlib.sha256(Path(self.path).read_bytes()).hexdigest()

    def loaded(self):
        s, _ = settings.load()
        return bases.load(s)


class LoadTests(BasesCase):
    def test_no_key_means_one_ai_corporate_base_at_kb_dir_and_current(self):
        found, current, warnings = self.loaded()
        self.assertEqual(len(found), 1)
        b = found[0]
        self.assertEqual((b.id, b.name, b.path, b.builtin), ("ai-corporate", "AI Corporate", self.kb, True))
        self.assertEqual(current, "ai-corporate")
        self.assertEqual(warnings, [])
        self.assertEqual([t.slug for t in b.topics], list(topics.TOPIC_SLUGS))

    def test_load_never_writes_the_file(self):
        before = self.digest()
        self.loaded()
        bases.find(self.loaded()[0], "AI Corporate")
        self.assertEqual(self.digest(), before)

    def test_rename_entry_for_ai_corporate_changes_the_name_only(self):
        self.write({"kb_dir": self.kb, "knowledge_bases": [
            {"id": "ai-corporate", "name": "Work AI", "path": "/elsewhere",
             "topics": [{"slug": "x", "name": "X"}]}]})
        found, _, _ = self.loaded()
        self.assertEqual(len(found), 1)
        self.assertEqual((found[0].name, found[0].path), ("Work AI", self.kb))
        self.assertEqual([t.slug for t in found[0].topics], list(topics.TOPIC_SLUGS))

    def test_bad_entries_are_skipped_with_a_warning_and_the_rest_kept(self):
        good = {"id": "cooking", "name": "Cooking", "path": os.path.join(self.dir, "C"),
                "topics": [{"slug": "recipes", "name": "Recipes"}]}
        many = [{"slug": "t%d" % i, "name": "T%d" % i} for i in range(13)]
        self.write({"kb_dir": self.kb, "knowledge_bases": [
            "not a dict",
            {"id": "Bad Id", "name": "X", "path": "/x"},
            {"id": "empty", "name": "", "path": "/x"},
            {"id": "rel", "name": "Rel", "path": "relative/folder"},
            {"id": "many", "name": "Many", "path": "/many", "topics": many},
            good,
            dict(good, name="Cooking again"),
        ]})
        found, _, warnings = self.loaded()
        self.assertEqual([b.id for b in found], ["ai-corporate", "cooking"])
        self.assertEqual(found[1].name, "Cooking")
        self.assertEqual(len(warnings), 6)

    def test_absent_topics_means_general(self):
        self.write({"kb_dir": self.kb, "knowledge_bases": [
            {"id": "misc", "name": "Misc", "path": os.path.join(self.dir, "M")}]})
        found, _, _ = self.loaded()
        self.assertEqual([(t.slug, t.name) for t in found[1].topics], [("general", "General")])

    def test_unknown_current_falls_back_to_ai_corporate_with_warning(self):
        self.write({"kb_dir": self.kb, "current_kb": "gone"})
        _, current, warnings = self.loaded()
        self.assertEqual(current, "ai-corporate")
        self.assertIn("current knowledge base not found; using AI Corporate", warnings)

    def test_find_matches_id_exactly_then_name_case_insensitively(self):
        bases.add("Cooking", topics=["Recipes"])
        found, _, _ = self.loaded()
        self.assertEqual(bases.find(found, "cooking").id, "cooking")
        self.assertEqual(bases.find(found, "COOKING").id, "cooking")
        self.assertEqual(bases.find(found, "ai corporate").id, "ai-corporate")
        self.assertIsNone(bases.find(found, "nope"))


class AddTests(BasesCase):
    def test_add_derives_id_and_default_folder_beside_kb_dir(self):
        b, existed = bases.add("Cooking", topics=["Recipes", "Techniques"])
        self.assertEqual(b.id, "cooking")
        self.assertEqual(b.path, os.path.join(self.dir, "Cooking"))
        self.assertTrue(os.path.isdir(b.path))
        self.assertFalse(existed)
        self.assertEqual([t.slug for t in b.topics], ["recipes", "techniques"])
        self.assertEqual(self.raw()["kb_dir"], self.kb)
        self.assertEqual(len(self.loaded()[0]), 2)

    def test_polish_letters_fold_in_the_id(self):
        b, _ = bases.add("Łódź notes")
        self.assertEqual(b.id, "lodz-notes")

    def test_clashing_id_gets_a_suffix(self):
        bases.add("Cooking")
        b, _ = bases.add("Cooking!", path=os.path.join(self.dir, "other"))
        self.assertEqual(b.id, "cooking-2")

    def test_duplicate_name_refused_case_insensitively(self):
        bases.add("Cooking")
        with self.assertRaises(bases.BaseError) as e:
            bases.add("cooking", path=os.path.join(self.dir, "x"))
        self.assertEqual(e.exception.reason, "name_taken")
        with self.assertRaises(bases.BaseError) as e:
            bases.add("ai corporate", path=os.path.join(self.dir, "y"))
        self.assertEqual(e.exception.reason, "name_taken")

    def test_overlapping_paths_refused(self):
        for p in (self.kb, os.path.join(self.kb, "inner"), self.dir):
            with self.assertRaises(bases.BaseError) as e:
                bases.add("Over %d" % len(p), path=p)
            self.assertEqual(e.exception.reason, "path_overlaps")

    def test_overlap_through_a_symlink_refused(self):
        os.makedirs(self.kb)
        link = os.path.join(self.dir, "link")
        os.symlink(self.kb, link)
        with self.assertRaises(bases.BaseError) as e:
            bases.add("Sneaky", path=os.path.join(link, "sub"))
        self.assertEqual(e.exception.reason, "path_overlaps")

    def test_existing_folder_adopted_without_touching_files(self):
        folder = os.path.join(self.dir, "Old")
        os.makedirs(os.path.join(folder, "notes"))
        note = Path(folder, "notes", "n.md")
        note.write_text("keep me")
        b, existed = bases.add("Old", path=folder)
        self.assertTrue(existed)
        self.assertEqual(note.read_text(), "keep me")
        self.assertEqual(sorted(os.listdir(folder)), ["notes"])

    def test_no_topics_means_general(self):
        b, _ = bases.add("Misc")
        self.assertEqual([t.slug for t in b.topics], ["general"])

    def test_bad_name_and_bad_topics(self):
        for name in ("", "   ", "x" * 61, "bad\x07name", "two\nlines"):
            with self.assertRaises(bases.BaseError) as e:
                bases.add(name, path=os.path.join(self.dir, "z"))
            self.assertEqual(e.exception.reason, "bad_name", name)
        for tops in (["A"] * 2, ["T%d" % i for i in range(13)], ["ok", "bad\x07"]):
            with self.assertRaises(bases.BaseError) as e:
                bases.add("Topics", topics=tops)
            self.assertEqual(e.exception.reason, "bad_topics")

    def test_a_name_without_latin_letters_gets_a_generated_id(self):
        b, _ = bases.add("日本料理", topics=["寿司", "Ramen"])
        self.assertRegex(b.id, r"^kb-[0-9a-f]{8}$")
        self.assertRegex(b.topics[0].slug, r"^topic-[0-9a-f]{8}$")
        self.assertEqual(b.topics[1].slug, "ramen")
        self.assertEqual(bases.find(self.loaded()[0], "日本料理").id, b.id)

    def test_folders_differing_only_in_case_overlap(self):
        os.makedirs(self.kb)
        with self.assertRaises(bases.BaseError) as e:
            bases.add("Lower", path=os.path.join(self.dir, "k"))
        self.assertEqual(e.exception.reason, "path_overlaps")
        b, _ = bases.add("Cooking")
        found, _, _ = self.loaded()
        self.assertEqual(bases.for_folder(found, b.path.upper()).id, "cooking")

    def test_bad_paths_are_refused(self):
        Path(self.dir, "file.txt").write_text("x")
        home = os.path.expanduser("~")
        for path in ("relative/folder", "~nobody-such-user/x", os.path.join(self.dir, "bad\nline"),
                     os.path.join(self.dir, "file.txt"), os.path.join(self.dir, "Thing.app"),
                     os.path.join(self.dir, "x.bundle"), home, os.path.dirname(home)):
            with self.assertRaises(bases.BaseError, msg=path) as e:
                bases.add("P%d" % abs(hash(path)), path=path)
            self.assertEqual(e.exception.reason, "bad_path", path)
        index = os.environ["MAGPIE_INDEX_DIR"]
        with self.assertRaises(bases.BaseError) as e:
            bases.add("Idx", path=index)
        self.assertEqual(e.exception.reason, "bad_path")

    def test_an_entry_whose_path_holds_a_control_character_is_skipped(self):
        self.write({"kb_dir": self.kb, "knowledge_bases": [
            {"id": "evil", "name": "Evil", "path": "/tmp/a\nb"}]})
        found, _, warnings = self.loaded()
        self.assertEqual([b.id for b in found], ["ai-corporate"])
        self.assertEqual(len(warnings), 1)

    def test_a_name_equal_to_another_id_is_taken(self):
        bases.add("Cooking", path=os.path.join(self.dir, "c1"))
        bases.rename("cooking", "Kitchen")
        with self.assertRaises(bases.BaseError) as e:
            bases.add("COOKING", path=os.path.join(self.dir, "c2"))
        self.assertEqual(e.exception.reason, "name_taken")
        with self.assertRaises(bases.BaseError) as e:
            bases.add("ai-corporate", path=os.path.join(self.dir, "c3"))
        self.assertEqual(e.exception.reason, "name_taken")
        self.assertEqual(bases.rename("cooking", "cooking").name, "cooking", "its own id is fine")

    def test_checks_run_against_the_file_as_written(self):
        # another writer added Cooking after this command started: the write still refuses
        real = settings.update_raw

        def racing(mutator):
            def both(raw):
                raw.setdefault("knowledge_bases", []).append(
                    {"id": "cooking", "name": "Cooking", "path": os.path.join(self.dir, "Other")})
                return mutator(raw)
            return real(both)
        with mock.patch.object(settings, "update_raw", racing):
            with self.assertRaises(bases.BaseError) as e:
                bases.add("Cooking")
        self.assertEqual(e.exception.reason, "name_taken")
        self.assertNotIn("knowledge_bases", self.raw())

    def test_unknown_keys_survive_every_write(self):
        self.write({"kb_dir": self.kb, "future_key": {"a": 1}})
        b, _ = bases.add("Cooking")
        bases.rename("cooking", "Kitchen")
        bases.edit("cooking", about="Food.")
        bases.use("cooking")
        bases.rename("ai-corporate", "Work")
        bases.remove("cooking")
        raw = self.raw()
        self.assertEqual(raw["future_key"], {"a": 1})
        self.assertEqual(raw["kb_dir"], self.kb)


class ChangeTests(BasesCase):
    def test_rename_ai_corporate_writes_a_name_only_entry(self):
        b = bases.rename("ai-corporate", "Work AI")
        self.assertEqual(b.name, "Work AI")
        self.assertIn({"id": "ai-corporate", "name": "Work AI"}, self.raw()["knowledge_bases"])
        self.assertEqual(self.loaded()[0][0].path, self.kb)

    def test_remove_keeps_folder_and_files_and_resets_current(self):
        b, _ = bases.add("Cooking")
        Path(b.path, "notes").mkdir()
        Path(b.path, "notes", "n.md").write_text("note")
        bases.use("cooking")
        bases.remove("cooking")
        self.assertEqual(Path(b.path, "notes", "n.md").read_text(), "note")
        found, current, _ = self.loaded()
        self.assertEqual([x.id for x in found], ["ai-corporate"])
        self.assertEqual(current, "ai-corporate")

    def test_remove_ai_corporate_refused(self):
        with self.assertRaises(bases.BaseError) as e:
            bases.remove("ai-corporate")
        self.assertEqual(e.exception.reason, "builtin_base")

    def test_edit_ai_corporate_path_updates_kb_dir_and_refuses_topics(self):
        new = os.path.join(self.dir, "NewK")
        bases.edit("ai-corporate", path=new)
        self.assertEqual(self.raw()["kb_dir"], new)
        for kw in ({"about": "x"}, {"topics": ["X"]}):
            with self.assertRaises(bases.BaseError) as e:
                bases.edit("ai-corporate", **kw)
            self.assertEqual(e.exception.reason, "builtin_base")

    def test_edit_topics_and_about(self):
        bases.add("Cooking", topics=["Recipes"])
        b = bases.edit("cooking", about="Food at home.", topics=["Baking", "Grilling"])
        self.assertEqual(b.about, "Food at home.")
        self.assertEqual([t.slug for t in b.topics], ["baking", "grilling"])

    def test_unknown_base_reason(self):
        for fn in (lambda: bases.use("nope"), lambda: bases.remove("nope"),
                   lambda: bases.rename("nope", "X"), lambda: bases.edit("nope", about="x")):
            with self.assertRaises(bases.BaseError) as e:
                fn()
            self.assertEqual(e.exception.reason, "unknown_base")

    def test_use_sets_current(self):
        bases.add("Cooking")
        bases.use("Cooking")
        self.assertEqual(self.raw()["current_kb"], "cooking")
        self.assertEqual(self.loaded()[1], "cooking")

    def test_profile_of_an_added_base(self):
        b, _ = bases.add("Cooking", about="Cooking at home", topics=["Recipes"])
        p = bases.profile(b)
        self.assertEqual(p.id, "cooking")
        self.assertIn("Cooking at home", p.mission)
        self.assertIn("`recipes`", p.mission)
        self.assertEqual(bases.profile(self.loaded()[0][0]).mission, topics.builtin_profile().mission)


if __name__ == "__main__":
    unittest.main()
