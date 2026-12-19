import unittest

from magpie import prompts
from magpie.topics import TOPIC_SLUGS as TOPICS


class PromptTests(unittest.TestCase):
    def test_mission_has_charter_sentence_and_topics(self):
        text = prompts.load("mission.md")
        self.assertIn("creating a new AI stack for a corporate organisation in the retail sector", text)
        for t in TOPICS:
            self.assertIn(t, text)

    def test_no_machine_paths(self):
        self.assertNotIn("/Users/", prompts.load("mission.md"))


if __name__ == "__main__":
    unittest.main()
