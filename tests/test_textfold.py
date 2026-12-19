import unittest

from magpie import textfold


class TextFoldTests(unittest.TestCase):
    def test_accents_dropped(self):
        self.assertEqual(textfold.fold("Zażółć gęślą jaźń"), "zazolc gesla jazn")

    def test_stroke_l_folded(self):
        self.assertEqual(textfold.fold("Łódź ł"), "lodz l")

    def test_case_folded(self):
        self.assertEqual(textfold.fold("GPT-5 Straße"), "gpt-5 strasse")

    def test_terms_split_on_punctuation(self):
        self.assertEqual(textfold.terms('a-b, c_d "e" (f)'), ["a", "b", "c", "d", "e", "f"])

    def test_digits_kept(self):
        self.assertEqual(textfold.terms("Llama 3.1 405B"), ["llama", "3", "1", "405b"])

    def test_hostile_query_has_only_words(self):
        self.assertEqual(textfold.terms('" OR NEAR( * -x:'), ["or", "near", "x"])

    def test_empty(self):
        self.assertEqual(textfold.terms(None), [])
        self.assertEqual(textfold.fold(None), "")


if __name__ == "__main__":
    unittest.main()
