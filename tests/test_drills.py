import json
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from service import voice
from service.activity import today
from service.cards import Vocabulary
from service.drill_tasks import MODES, TRANSLATIONS, brief
from service.drills import Drills
from service.library import CATALOG
from service.word_check import NEAR, RIGHT, WRONG, WordCheck, senses, sentence


def record(case, *phrases):
    """Pretend that these phrases have a recording."""
    known = {voice.name(text): 1 for text in phrases}
    patcher = patch.object(voice, "index", known)
    patcher.start()
    case.addCleanup(patcher.stop)


class DrillTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.path = Path(tmp.name)
        self.v = Vocabulary(self.path / "demo")
        self.addCleanup(self.v.close)
        self.lib = self.v.library
        self.d = Drills(self.lib)
        self.card = self.lib.first["pocket"]
        self.lib.edit("create", None, "Одна карточка", self.card, True)
        entry = self.lib.entries[self.card]
        record(self, entry.word, entry.front)

    def start(self, mode, **more):
        return self.d({"action": "start", "mode": mode, "source": "p1", **more})

    def answer(self, task, answer):
        return self.d({"action": "answer", "answer": answer, "token": task["token"]})

    def solve(self, q):
        """Answer the only question about the pocket card correctly."""
        mode, entry = q["mode"], self.lib.entries[self.card]
        if mode in ("build", "letters"):
            target = entry.front.rstrip(".") if mode == "build" else entry.word
            left, order = list(enumerate(q["parts"])), []
            text = target.lower()
            while left:
                index, part = next((i, p) for i, p in left if text.startswith(p.lower())
                                   and (mode == "letters" or text[len(p):][:1] in ("", " ")))
                order.append(index)
                left.remove((index, part))
                text = text[len(part):].strip()
            return self.answer(q, order)
        if mode == "translate":
            self.d({"action": "reveal", "token": q["token"]})
            return self.d({"action": "rate", "token": q["token"], "correct": True})
        if mode == "pairs":
            meanings = {brief(e, 46): e.word for e in self.lib.entries.values()}
            return self.answer(q, [next(i for i, m in enumerate(q["meanings"]) if meanings[m] == word) for word in q["words"]])
        if "options" in q:
            right = brief(entry) if mode == "meaning" else entry.word
            return self.answer(q, q["options"].index(right))
        return self.answer(q, entry.front if mode == "dictation" else "  POCKET. ")

    def test_grading_and_scope_do_not_change_anki(self):
        state = self.v.view()
        before = self.v.col.db.all("select id, did, reps, due, queue, type from cards")
        done = set()
        for mode in MODES:
            try:
                q = self.start(mode)
            except ValueError:
                # The demo card has no list of related words and no translated phrases.
                self.assertIn(mode, ("nuance", "phrase"))
                continue
            done.add(MODES[mode].name)
            with self.subTest(mode=mode):
                self.assertEqual(q["total"], 1)
                self.assertTrue({"example", "word", "target", "cid", "correct", "questions", "key", "card"}.isdisjoint(q))
                if mode not in ("choice", "insert", "listen", "pairs", "meaning"):
                    self.assertNotIn("pocket", json.dumps({**q, "parts": None}))
                if mode in ("listen", "spell", "dictation"):
                    self.assertNotIn("prompt", q)
                    self.assertTrue(q["audio"].startswith("/audio/"))
                if mode in ("gap", "insert"):
                    self.assertIn("___", q["sentence"])
                if mode == "translate":
                    with self.assertRaises(ValueError):
                        self.d({"action": "rate", "token": q["token"], "correct": True})
                result = self.solve(q)
                self.assertTrue(result["correct"])
                self.assertEqual(result["score"], 1)
                self.assertEqual(result["card"]["word"], "pocket")
                end = self.d({"action": "next", "token": q["token"]})
                self.assertTrue(end["done"])
                self.assertIn("pocket", [w["word"] for w in end["words"]])
                self.assertIsNone(self.d()["session"])
        self.assertEqual({m["name"] for m in self.d.daily(today())["modes"]}, done)
        self.assertGreaterEqual(len(done), 12)
        self.assertEqual(self.d.daily("2000-01-01")["modes"], [])
        self.assertEqual(before, self.v.col.db.all("select id, did, reps, due, queue, type from cards"))
        self.assertEqual(self.v.view()["version"], state["version"])
        self.assertEqual(self.lib.active, "all")

    def test_errors_separate_by_mode_and_profile_resume_without_double_count(self):
        q = self.start("reverse")
        wrong = self.answer(q, "x")
        self.assertEqual(self.answer(q, "pocket"), wrong)
        self.assertEqual(Drills(self.lib)()["session"], wrong)
        gap = self.start("gap")
        with self.assertRaises(ValueError):
            self.answer(q, "x")
        self.d({"action":"skip","token":gap["token"]})
        self.assertEqual(self.d()["errors"], 2)
        retry = self.d({"action":"errors","mode":"gap"})
        self.assertEqual(retry["mode"],"gap")
        self.answer(retry,"pocket")
        stats = self.d.daily(today())
        self.assertEqual(stats["errors"], 1)
        self.assertEqual(sum(m["attempts"] for m in stats["modes"]), 3)
        self.assertEqual(self.d({"action":"errors"})["mode"],"reverse")
        other = Vocabulary(self.path / "other")
        self.addCleanup(other.close)
        self.assertEqual(Drills(other.library).daily(today()), {"errors":0, "modes":[]})
        self.assertIsNone(Drills(other.library)()["session"])

    def test_quick_seen_and_invalid_requests(self):
        self.lib.edit("study", "p1", "", None, None)
        self.assertEqual(self.d({"action":"quick"})["total"],1)
        self.lib.edit("study", "all", "", None, None)
        self.assertEqual(self.d({"action":"quick"})["total"],5)
        self.v.grade(self.v.view()["version"], 4)
        self.assertEqual(self.d({"action":"quick"})["total"],1)
        for invalid in ([], {}, {"action":"start","mode":[]},
                        {"action":"start","mode":"reverse","source":[]},
                        {"action":"quick","size":True},{"action":"quick","size":10000}):
            with self.assertRaises(ValueError):
                self.d(invalid)
        for mode, answer in [("build",[0,0]),("choice",True),("choice",-1),("gap",""),("reverse",[]),
                             ("letters",[0]),("pairs",[0,0,0,0]),("dictation","x"*400),("meaning","pocket")]:
            with self.assertRaises(ValueError):
                self.answer(self.start(mode),answer)
        self.assertEqual(self.d.daily(today())["modes"],[])

    def test_words_recognised_on_cards_are_written_from_memory(self):
        self.assertEqual(self.d()["firm"], [0, 0])
        with self.assertRaises(ValueError):
            self.d({"action": "recall"})
        db = self.lib.col.db
        cards = [cid for cid in self.lib.entries if cid != self.card][:6]
        db.execute("update cards set type=2,queue=2,reps=4,ivl=6 where id=?", cards[0])
        for cid in [self.card, *cards[1:]]:
            db.execute("update cards set type=2,queue=2,reps=4,ivl=7 where id=?", cid)
        self.assertEqual(self.d()["firm"], [6, 0])
        q = self.d({"action": "recall", "size": 10})
        self.assertEqual(q["total"], 6)
        state = self.d._load()
        self.assertLessEqual({x["mode"] for x in state["questions"]}, {"reverse", "gap", "phrase"})
        self.assertNotIn(cards[0], {x["cid"] for x in state["questions"]})
        # A written word goes to the end of the next round, a mistake keeps its place at the beginning.
        self.d._step(self.card, 3, True)
        self.d._step(cards[1], 3, False)
        self.assertEqual(self.d()["firm"], [6, 1])
        self.d({"action": "recall", "size": 5})
        self.assertNotIn(self.card, {x["cid"] for x in self.d._load()["questions"]})
        # Step by step training does not return to recognition for them either.
        self.d({"action": "start", "source": "seen", "level": 0, "size": 10})
        levels = {x["cid"]: MODES[x["mode"]].level for x in self.d._load()["questions"]}
        self.assertEqual({levels[cid] for cid in cards[1:]}, {3})
        self.assertLess(levels[cards[0]], 3)

    def test_steps_rise_with_difficulty_and_fall_after_a_mistake(self):
        def step():
            return self.d._steps().get(self.card, 0)
        for level, expected in ((1, 1), (2, 2), (3, 3)):
            q = self.d({"action": "start", "source": "p1", "level": level})
            self.assertEqual(q["level"], level)
            self.solve(q)
            self.assertEqual(step(), expected)
        # An easier exercise does not lower the step, a mistake does.
        self.solve(self.start("choice"))
        self.assertEqual(step(), 3)
        q = self.start("letters")
        self.d({"action": "skip", "token": q["token"]})
        self.assertEqual(step(), 1)
        q = self.d({"action": "start", "source": "p1", "level": 0})
        self.assertEqual(q["level"], 2)
        menu = self.d()
        # The first exercise could be «Найди пары» with three more words.
        self.assertIn(menu["words"], ([1, 0, 0], [4, 0, 0]))
        mine = next(s for s in menu["sections"] if s["key"] == "mine")["items"]
        self.assertEqual([(g["name"], g["count"], g["done"], g["percent"]) for g in mine if g["key"] == "p1"],
                         [("Одна карточка", 1, 0, 33)])

    def test_sections_are_split_into_stable_blocks(self):
        section = self.d({"action": "section", "source": "all"})
        self.assertEqual(sum(b["count"] for b in section["blocks"]), section["count"])
        self.assertEqual(section["next"], 1)
        self.assertEqual(section["blocks"], self.d({"action": "section", "source": "all"})["blocks"])
        block = self.d({"action": "words", "source": "all", "block": 1})
        self.assertEqual(len(block["words"]), section["blocks"][0]["count"])
        self.assertTrue(all(w["word"] and w["meaning"] and w["example"] for w in block["words"]))
        q = self.d({"action": "start", "source": "all", "block": 1, "level": 0})
        self.assertEqual(q["total"], len(block["words"]))
        self.assertIn("Блок 1", q["label"])
        cids = {item["cid"] for item in self.d._load()["questions"]}
        self.assertEqual(cids, {w["id"] for w in block["words"]})
        for bad in ({"source": "all", "block": 0}, {"source": "all", "block": True}, {"source": "nope", "block": 1}, {}):
            with self.assertRaises(ValueError):
                self.d({"action": "words", **bad})
        with self.assertRaises(ValueError):
            self.d({"action": "section", "source": []})

    def test_known_words_are_finished_and_never_asked(self):
        version = self.v.view()["version"]
        known = self.v.view()["card"]["id"]
        self.v.mark_known(version)
        self.lib.edit("membership", "p1", "", known, True)
        section = self.d({"action": "section", "source": "p1"})
        self.assertEqual((section["count"], section["done"]), (2, 1))
        q = self.d({"action": "start", "source": "p1", "block": 1, "level": 1})
        self.assertEqual(q["total"], 1)

    def test_synonym_and_slip_get_another_try_without_a_mistake(self):
        q = self.start("reverse")
        again = self.answer(q, "poket")
        self.assertNotIn("correct", again)
        self.assertIn("написание", again["note"])
        self.assertEqual(self.d()["errors"], 0)
        self.assertTrue(self.answer(q, "pocket")["correct"])
        other = next(cid for cid, e in self.lib.entries.items() if cid != self.card and e.word.isalpha())
        word = self.lib.entries[other].word.lower()
        with patch.object(WordCheck, "alike", return_value={other}):
            q = self.start("reverse")
            again = self.answer(q, word)
            self.assertNotIn("correct", again)
            self.assertIn(f"По смыслу «{word}» подходит", again["note"])
            shown = self.d({"action": "skip", "token": q["token"]})
        self.assertTrue(shown["correct"])
        self.assertEqual(self.d()["errors"], 0)
        q = self.start("reverse")
        self.answer(q, "poket")
        self.assertFalse(self.answer(q, "poket")["correct"])
        self.assertEqual(self.d()["errors"], 1)

    def test_exact_translation_needs_no_self_assessment(self):
        q = self.start("translate")
        example = self.lib.entries[self.card].front
        shown = self.d({"action": "reveal", "token": q["token"], "answer": example.lower().rstrip(".")})
        self.assertTrue(shown["correct"])
        q = self.start("translate")
        self.assertNotIn("correct", self.d({"action": "reveal", "token": q["token"], "answer": "something else"}))

    def test_audio_modes_need_recordings(self):
        with patch.object(voice, "index", {}):
            menu = self.d()
            self.assertFalse(menu["audio"])
            self.assertFalse({"listen", "spell", "dictation"} & {m["key"] for m in menu["modes"]})
            with self.assertRaises(ValueError):
                self.start("spell")
        with patch.object(voice, "index", {voice.name(self.lib.entries[self.card].word): 1}):
            menu = self.d()
            self.assertTrue(menu["audio"])
            self.assertEqual({"listen", "spell"}, {"listen", "spell", "dictation"} & {m["key"] for m in menu["modes"]})
            self.assertTrue(self.start("spell")["audio"])

    def test_session_from_an_older_version_is_dropped(self):
        self.start("reverse")
        state = self.d._load()
        state["questions"][0]["mode"] = "removed"
        with self.lib.db:
            self.lib.db.execute("update drill_session set state=?", (json.dumps(state),))
        self.assertIsNone(self.d()["session"])

    def test_seed_levels_and_inflected_gap(self):
        seed = Path(os.getenv("TEST_SEED") or (Path(__file__).resolve().parents[1] / "data" / "seed.apkg"))
        if not seed.exists():
            self.skipTest("Local seed is optional")
        profile = Vocabulary(self.path / "seed", seed)
        self.addCleanup(profile.close)
        drills = Drills(profile.library)
        # Keep the complete original translations. New words without a prepared
        # sentence translation use the existing free production exercise.
        levels = [cid for group in CATALOG["topics"] if group.get("section") == "levels"
                  for cid in profile.library.groups[group["key"]][2]]
        translated = [cid for cid in levels if profile.library.entries[cid].front in TRANSLATIONS]
        self.assertGreaterEqual(len(translated), 160)
        for cid in [translated[0], next(c for c in levels if c not in translated)]:
            question = drills.tasks.build("translate", cid, levels)
            self.assertTrue(question["prompt"])
            self.assertEqual(question["translation"], cid in translated)
        profile.library.edit("create", None, "Формы", profile.library.first["cook"], True)
        gap = drills({"action":"start","mode":"gap","source":"p1"})
        self.assertNotIn("cooks", json.dumps(gap))
        self.assertTrue(drills({"action":"answer","token":gap["token"],"answer":"cooks"})["correct"])

    def test_seed_answers(self):
        seed = Path(os.getenv("TEST_SEED") or (Path(__file__).resolve().parents[1] / "data" / "seed.apkg"))
        if not seed.exists():
            self.skipTest("Local seed is optional")
        profile = Vocabulary(self.path / "seed", seed)
        self.addCleanup(profile.close)
        first, check = profile.library.first, WordCheck(profile.library)
        for word, answer, target, verdict in [
                ("big", "large", "", NEAR), ("big", "Big!", "", RIGHT), ("film", "movie", "", NEAR),
                ("give up", "quit", "", NEAR), ("borrow", "lend", "", WRONG), ("borrow", "to borrow", "", RIGHT),
                ("borrow", "borow", "", NEAR), ("the bush", "bush", "", RIGHT),
                ("i'd love to, but i can't", "I would love to, but I cannot", "", RIGHT),
                ("cook", "cook", "cooks", NEAR), ("buy", "purchased", "bought", NEAR), ("buy", "bought", "bought", RIGHT)]:
            with self.subTest(word=word, answer=answer):
                result = check.word(first[word], answer, target or profile.library.entries[first[word]].word, bool(target))
                self.assertEqual(result[0], verdict)
        self.assertIn("давать взаймы", check.word(first["borrow"], "lend", "borrow")[1])
        self.assertEqual(check.heard(first["sun"], "son", "sun")[0], NEAR)


class WordCheckTest(unittest.TestCase):
    def test_meanings_keep_notes_that_matter(self):
        self.assertEqual(senses("гл. брать взаймы, одалживать (у кого-то) (в списке — borrowed)"),
                         {"брать взаймы": "", "одалживать": "у кого-то"})
        self.assertEqual(senses("сущ. капот (амер.); вытяжка"), {"капот": "", "вытяжка": ""})

    def test_sentences(self):
        target = "We can't meet at the station."
        self.assertEqual(sentence("we cannot meet at the station", target), (RIGHT, []))
        self.assertEqual(sentence("We can meet at station", target), (NEAR, [1, 4]))
        self.assertEqual(sentence("They know", target)[0], WRONG)
        self.assertEqual(sentence("Yesterday I called Anna", "I called Anna yesterday."), (RIGHT, []))
