"""Check the hand-written cards of the first words without building the vocabulary."""
import json
from pathlib import Path
import re
import sys
import unittest

ROOT = Path(__file__).parents[1]
sys.path.insert(0, str(ROOT / "tools"))
import basic_cards  # noqa: E402

from service.drill_tasks import PHRASE, RELATED  # noqa: E402
from service.library import plain  # noqa: E402


class BasicCardsTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.cards = basic_cards.read()
        cls.backs = {word: basic_cards.back(card, "/x/", "Произносится.") for word, card in cls.cards.items()}

    def test_every_example_is_translated_for_the_exercises(self):
        self.assertEqual(len(self.cards), 231)
        for word, card in self.cards.items():
            with self.subTest(word=word):
                examples = [pair for _, pairs in card["meanings"] for pair in pairs]
                found = PHRASE.findall(self.backs[word])
                self.assertEqual([english.strip('"') for english, _ in found], [english for english, _ in examples])
                self.assertEqual(len(set(examples)), len(examples))
                rows = RELATED.findall(self.backs[word])
                self.assertEqual([plain(name) for name, _ in rows], [name for name, _ in card["theme"][1]])
                self.assertTrue(all(re.search("[а-яё0-9]", note) for _, note in rows))

    def test_new_examples_have_a_translation(self):
        translations = json.loads((ROOT / "service" / "translations.json").read_text("utf8"))
        for word, card in self.cards.items():
            if card["front"]:
                form = word.capitalize() if card["front"].startswith("~") else word
                with self.subTest(word=word):
                    self.assertEqual(translations[card["front"].replace("~", form)], card["translation"])

    def test_heading_gives_a_russian_hint(self):
        for word, card in self.cards.items():
            with self.subTest(word=word):
                heading = re.sub(r"\([^()]*[A-Za-z][^()]*\)", "", card["heading"])
                self.assertNotRegex(heading, "[A-Za-z]")
                self.assertRegex(heading.split(" ", 1)[1], "[а-яё]")


if __name__ == "__main__":
    unittest.main()
