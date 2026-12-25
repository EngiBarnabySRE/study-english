"""Texts written for the app and the forms of words in them."""
from contextlib import closing
from pathlib import Path
import re
from tempfile import TemporaryDirectory
import unittest

from service.authored import FOLDER, spot, texts
from service.cards import Vocabulary
from service.forms import bases, forms
from service.reader_pool import GENRES, SUBJECTS, index

SIZES = {"A1": (140, 210), "A2": (210, 310), "B1": (300, 520), "B2": (420, 620)}


class TextsTest(unittest.TestCase):
    def test_structure_of_every_text(self):
        keys = re.findall(r"(?m)^# (..) \| (\w+) \|", "".join(p.read_text("utf8") for p in sorted(FOLDER.glob("*.txt"))))
        self.assertEqual(len(keys), len(texts()))
        for key, item in texts().items():
            with self.subTest(key=key):
                self.assertIn(item["topic"], SUBJECTS)
                self.assertIn(item["genre"], GENRES)
                self.assertIn(item["voice"], ("man", "woman"))
                self.assertTrue(item["open"].endswith((".", "?", "!")))
                low, high = SIZES[item["level"]]
                self.assertTrue(low <= index("A1")[key]["words"] <= high, index("A1")[key]["words"])
                for part in item["parts"]:
                    self.assertRegex(part["ru"], "[а-я]")
                    self.assertNotRegex(part["en"], "[а-яА-Я|=]|[a-z]’[a-z]")
                    self.assertEqual(part["en"].count("\n"), part["ru"].count("\n"))
                self.assertEqual({w for p in item["parts"] for w in p["words"]}, set(item["glossary"]))
                self.assertGreaterEqual(len(item["glossary"]), 3)
                self.assertEqual(len(item["questions"]), 3)
                for q in item["questions"]:
                    self.assertEqual(len(set(q["options"])), 3)
                    self.assertTrue(q["why"].endswith((".", "!", "?", "”", "»")))
                    self.assertEqual(bool(re.search("[а-я]", q["q"])), item["level"] in ("A1", "A2"))

    def test_right_answers_do_not_stand_out(self):
        for level in SIZES:
            questions = [q for x in texts().values() if x["level"] == level for q in x["questions"]]
            places = [sum(q["correct"] == i for q in questions) for i in range(3)]
            # A few letters are not a hint, a noticeably longer answer is.
            longest = sum(len(q["options"][q["correct"]]) > 1.2 * max(
                len(o) for i, o in enumerate(q["options"]) if i != q["correct"]) for q in questions)
            self.assertGreater(min(places), len(questions) * .12, (level, places))
            self.assertLess(longest, len(questions) * .15, (level, longest))

    def test_phrase_is_found_as_a_whole(self):
        self.assertIsNone(spot("art", "a party started"))
        self.assertIsNone(spot("cat", "The cat's bowl"))
        self.assertEqual(spot("in order", "Put them In Order, please.").group(), "In Order")


class FormsTest(unittest.TestCase):
    def test_forms_and_back(self):
        for word, form in dict(ask="asked", take="took", plan="planned", hope="hoping", die="dying", city="cities", big="bigger",
                               happy="happiest", agree="agreed", travel="travelled", shelf="shelves", go="goes",
                               prefer="preferred", visit="visited", leave="left", make="making", be="was").items():
            with self.subTest(form=form):
                self.assertIn(form, forms(word))
                self.assertIn(word, bases(form))
        self.assertIn("neighbour", bases("neighbour's"))
        for word, wrong in dict(plane="planned", let="letter", new="news", corn="corner", see="seed", it="it's", star="staring").items():
            self.assertNotIn(word, bases(wrong))

    def test_popup_explains_forms_and_phrases_and_saves_them(self):
        with TemporaryDirectory() as folder, closing(Vocabulary(Path(folder) / "one")) as v:
            read, lib = v.reading, v.library
            word = next(w for w in lib.first if re.fullmatch("[a-z]{4,9}[bcdfgklmnprt]", w) and w + "s" not in lib.first)
            key = next(k for k, x in texts().items() if any(" " in w and w not in lib.first for w in x["glossary"]))
            page = read(dict(action="open", key=key))
            part, phrase = next((i, w) for i, p in enumerate(page["parts"]) for w in p["words"] if " " in w and w not in lib.first)
            self.assertTrue(page["parts"][part]["words"][phrase]["focus"])
            total = len(lib.entries)
            saved = read(dict(action="save", key=key, level="A1", part=part, word=phrase))
            self.assertTrue(saved["parts"][part]["words"][phrase]["saved"])
            self.assertEqual(len(lib.entries), total + 1)
            note = lib.entries[lib.first[phrase]]
            self.assertIn(phrase, note.front.lower())
            self.assertEqual(note.short, texts()[key]["glossary"][phrase])

            parts = [dict(en=f"Two {word}s here.", ru="", words={})]
            info = read.glossary(parts, saved=read.settings()[2])[0]["words"][word + "s"]
            self.assertEqual((info["base"], info["meaning"]), (word, lib.entries[lib.first[word]].short))
            self.assertFalse(info["saved"])
            name = read.save(read.glossary(parts, read.settings()[2]), dict(part=0, word=word + "s"), read.settings()[2])
            self.assertIn(lib.first[word], lib.groups[name][2])
            self.assertEqual(len(lib.entries), total + 1)


if __name__ == "__main__":
    unittest.main()
