import json
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from service.activity import today
from service.cards import Vocabulary
from service.drills import Drills, MODES, TRANSLATIONS
from service.library import CATALOG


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

    def start(self, mode):
        return self.d({"action": "start", "mode": mode, "source": "p1"})

    def answer(self, task, answer):
        return self.d({"action": "answer", "answer": answer, "token": task["token"]})

    def test_grading_and_scope_do_not_change_anki(self):
        state = self.v.view()
        before = self.v.col.db.all("select id, did, reps, due, queue, type from cards")
        for mode in MODES:
            q = self.start(mode)
            self.assertEqual(q["total"], 1)
            self.assertTrue({"example", "word", "target", "cid", "correct", "questions"}.isdisjoint(q))
            if mode == "build":
                target = self.lib.entries[self.card].front
                self.assertNotEqual(" ".join(q["parts"]), target)
                order = sorted(range(len(q["parts"])), key=lambda i:target.index(q["parts"][i]))
                result = self.answer(q, order)
            elif mode == "choice":
                self.assertEqual(len(set(q["options"])), 4)
                result = self.answer(q, q["options"].index("pocket"))
            elif mode == "translate":
                self.assertTrue(q["translation"])
                with self.assertRaises(ValueError):
                    self.d({"action":"rate", "token":q["token"], "correct":True})
                shown = self.d({"action":"reveal", "token":q["token"]})
                self.assertEqual(TRANSLATIONS[shown["example"]], q["prompt"])
                result = self.d({"action":"rate", "token":q["token"], "correct":True})
            else:
                self.assertNotIn("pocket", json.dumps(q))
                if mode=="gap":
                    self.assertIn("___", q["sentence"])
                result = self.answer(q, "  POCKET. ")
            self.assertTrue(result["correct"])
            self.assertEqual(result["score"], 1)
            end = self.d({"action":"next", "token":q["token"]})
            self.assertTrue(end["done"])
            self.assertIsNone(self.d()["session"])
        self.assertEqual(len(self.d.daily(today())["modes"]), 5)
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
        for mode, answer in [("build",[0,0]),("choice",True),("choice",-1),("gap",""),("reverse",[])]:
            with self.assertRaises(ValueError):
                self.answer(self.start(mode),answer)
        self.assertEqual(self.d.daily(today())["modes"],[])

    def test_quick_one_card_each_mode_and_missing_gap(self):
        self.lib.edit("study", "p1", "", None, None)
        for mode in MODES:
            def select_mode(seq):
                if mode in seq:
                    seq.insert(0, seq.pop(seq.index(mode)))
            with self.subTest(mode=mode), patch("service.drills.RNG.shuffle", side_effect=select_mode):
                q = self.d({"action":"quick"})
                self.assertEqual(q["mode"], mode)
                self.assertEqual(q["total"], 1)
                if mode == "translate":
                    self.d({"action":"reveal", "token":q["token"]})
                    result = self.d({"action":"rate", "token":q["token"], "correct":False})
                else:
                    result = self.d({"action":"skip", "token":q["token"]})
                self.assertFalse(result["correct"])
                self.assertTrue(self.d({"action":"next", "token":q["token"]})["done"])
                if mode == "gap":
                    with patch.object(self.d, "_gap", return_value=None):
                        self.assertEqual(self.d({"action":"quick"})["mode"], "reverse")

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
            question = drills._question("translate", cid, levels)
            self.assertTrue(question["prompt"])
            self.assertEqual(question["translation"], cid in translated)
        profile.library.edit("create", None, "Формы", profile.library.first["cook"], True)
        gap = drills({"action":"start","mode":"gap","source":"p1"})
        self.assertNotIn("cooks", json.dumps(gap))
        self.assertTrue(drills({"action":"answer","token":gap["token"],"answer":"cooks"})["correct"])
