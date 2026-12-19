import os
import tempfile
import unittest
from pathlib import Path

from magpie import entities


def put(kb, name, front):
    d = Path(kb) / "notes"
    d.mkdir(parents=True, exist_ok=True)
    (d / name).write_text("---\ntitle: \"T\"\n%s\n---\n\n# T\n" % front, encoding="utf-8")


class KeyTests(unittest.TestCase):
    def test_entity_key_folds_case_punctuation_accents_and_l_stroke(self):
        self.assertEqual(entities.entity_key("GPT-5"), entities.entity_key("gpt 5"))
        self.assertEqual(entities.entity_key("Mistral AI"), entities.entity_key("mistral.ai"))
        self.assertEqual(entities.entity_key("Zażółć Łódź"), entities.entity_key("zazolc lodz"))
        self.assertEqual(entities.entity_key("Café"), "cafe")
        self.assertEqual(entities.entity_key(None), "")


class CleanNamesTests(unittest.TestCase):
    def test_list_is_trimmed_and_collapsed(self):
        self.assertEqual(entities.clean_names(["  Open   AI ", "Anthropic"]), ["Open AI", "Anthropic"])

    def test_single_string_becomes_one_item(self):
        self.assertEqual(entities.clean_names("Anthropic"), ["Anthropic"])

    def test_numbers_and_other_types_are_empty(self):
        self.assertEqual(entities.clean_names(5), [])
        self.assertEqual(entities.clean_names({"a": 1}), [])
        self.assertEqual(entities.clean_names(None), [])

    def test_mixed_types_keep_strings_only(self):
        self.assertEqual(entities.clean_names(["A", 3, None, ["x"], "B"]), ["A", "B"])

    def test_empty_and_over_long_names_are_dropped(self):
        self.assertEqual(entities.clean_names(["", "   ", "x" * 61, "ok", "--"]), ["ok"])

    def test_duplicates_by_key_keep_first_spelling(self):
        self.assertEqual(entities.clean_names(["GPT-5", "gpt 5", "Gpt5", "Claude"]), ["GPT-5", "Claude"])

    def test_cap(self):
        self.assertEqual(len(entities.clean_names(["n%d" % i for i in range(30)])), 12)
        self.assertEqual(len(entities.clean_names(["n%d" % i for i in range(30)], cap=3)), 3)


class CleanTagsTests(unittest.TestCase):
    def test_tags_are_slugged_deduped_and_capped(self):
        got = entities.clean_tags(["Open Models", "open-models", "Cost!", "", "???", "x" * 31])
        self.assertEqual(got, ["open-models", "cost"])
        self.assertEqual(len(entities.clean_tags(["t%d" % i for i in range(20)])), 8)

    def test_tags_from_a_string_or_junk(self):
        self.assertEqual(entities.clean_tags("Agents"), ["agents"])
        self.assertEqual(entities.clean_tags(7), [])


class CanonicaliseTests(unittest.TestCase):
    def test_known_spelling_wins(self):
        self.assertEqual(entities.canonicalise(["openai", "Mistral"], ["OpenAI"]), ["OpenAI", "Mistral"])

    def test_no_known_or_bad_known_keeps_names(self):
        self.assertEqual(entities.canonicalise(["A"], []), ["A"])
        self.assertEqual(entities.canonicalise(["A"], None), ["A"])

    def test_two_spellings_collapse(self):
        self.assertEqual(entities.canonicalise(["gpt5", "GPT 5"], ["GPT-5"]), ["GPT-5"])


class KnownNamesTests(unittest.TestCase):
    def setUp(self):
        self.kb = tempfile.mkdtemp()

    def test_missing_folder_is_empty(self):
        self.assertEqual(entities.known_names(os.path.join(self.kb, "nope")),
                         {"vendors": [], "models": [], "tools": []})

    def test_counts_across_notes_and_breaks_ties_alphabetically(self):
        put(self.kb, "a.md", 'vendors: ["Zed", "Anthropic"]\nmodels: ["GPT-5"]')
        put(self.kb, "b.md", 'vendors: ["Anthropic", "Mistral"]\ntools: ["LangChain"]')
        got = entities.known_names(self.kb)
        self.assertEqual(got["vendors"], ["Anthropic", "Mistral", "Zed"])
        self.assertEqual(got["models"], ["GPT-5"])
        self.assertEqual(got["tools"], ["LangChain"])
        self.assertEqual(entities.known_names(self.kb), got)

    def test_broken_note_and_side_files_are_skipped(self):
        put(self.kb, "a.md", 'vendors: ["Anthropic"]')
        put(self.kb, "a.source.md", 'vendors: ["Ghost"]')
        put(self.kb, "a.transcript.md", 'vendors: ["Ghost"]')
        (Path(self.kb) / "notes" / "bad.md").write_bytes(b"\xff\xfe not a note")
        self.assertEqual(entities.known_names(self.kb)["vendors"], ["Anthropic"])

    def test_limit_and_awkward_names(self):
        put(self.kb, "a.md", 'vendors: ["Acme, Inc.", "Say \\"hi\\" Ltd"]')
        self.assertEqual(entities.known_names(self.kb)["vendors"], ["Acme, Inc.", 'Say "hi" Ltd'])
        self.assertEqual(len(entities.known_names(self.kb, limit=1)["vendors"]), 1)

    def test_read_baseline(self):
        self.assertIsNone(entities.read_baseline(self.kb))
        Path(self.kb, "baseline.md").write_text("  \n", encoding="utf-8")
        self.assertIsNone(entities.read_baseline(self.kb))
        Path(self.kb, "baseline.md").write_text("We use X.", encoding="utf-8")
        self.assertEqual(entities.read_baseline(self.kb), "We use X.")


if __name__ == "__main__":
    unittest.main()
