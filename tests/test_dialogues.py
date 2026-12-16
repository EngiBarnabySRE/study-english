import sqlite3
import tempfile
import unittest
from contextlib import closing
from pathlib import Path
from unittest.mock import patch

from service.activity import today
from service.dialogues import Dialogues, SCENARIOS


def answer(session, picked):
    return {"action": "answer", "key": session["key"], "token": session["token"], "picked": picked}


def replay(session):
    return {"action": "restart", "key": session["key"], "token": session["token"]}


class DialogueTests(unittest.TestCase):
    def setUp(self):
        self.db = sqlite3.connect(":memory:")
        self.addCleanup(self.db.close)
        self.play = Dialogues(self.db)

    def test_all_branches_all_mistakes_and_replay(self):
        self.assertEqual(len(SCENARIOS), 8)
        for key, scene in SCENARIOS.items():
            with self.subTest(scenario=key):
                start = self.play({"action": "start", "key": key})
                self.assertNotIn("nodes", start)
                nodes = scene["nodes"]
                visited = {"start"}
                endings = set()
                branches = {i: item["next"] for i, item in enumerate(nodes["start"]["choices"])
                            if "next" in item}
                self.assertEqual(len(set(branches.values())), 2)
                for first in branches:
                    state = start
                    node = "start"
                    for step in range(scene["total"]):
                        visited.add(node)
                        self.assertFalse(state["done"])
                        self.assertEqual(len(state["history"]), step)
                        self.assertTrue(state["task"] and state["hint"])
                        self.assertEqual(state["line"], nodes[node]["line"])
                        options = nodes[node]["choices"]
                        self.assertEqual(state["choices"], [x["say"] for x in options])
                        wrong = [i for i, option in enumerate(options)
                                 if "next" not in option and "end" not in option]
                        self.assertTrue(wrong)
                        for picked in wrong:
                            state = self.play(answer(state, picked))
                            self.assertEqual(state["line"], nodes[node]["line"])
                            self.assertEqual(state["mistakes"][-1]["why"], options[picked]["why"])
                            with self.assertRaises(ValueError):
                                self.play(answer(state, picked))
                        choice = first if step == 0 else next(i for i in range(len(options)) if i not in wrong)
                        state = self.play(answer(state, choice))
                        self.assertEqual(state["history"][-1]["say"], options[choice]["say"])
                        if not state["done"]:
                            node = options[choice]["next"]
                    self.assertTrue(state["done"])
                    self.assertNotIn("choices", state)
                    self.assertEqual(state["score"], 0)
                    endings.add(state["line"])
                    start = self.play(replay(state))
                    self.assertFalse(start["history"] or start["mistakes"])
                self.assertEqual(len(endings), 2)
                self.assertEqual(visited, set(nodes))
        self.assertEqual(self.play.daily(today())["completed"], 8)

    def test_resume_after_exit_and_isolation(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "sets.sqlite"
            with closing(sqlite3.connect(path)) as db:
                play = Dialogues(db)
                start = play({"action": "next"})
                self.assertEqual(start["key"], "hotel")
                state = play(answer(start, 2))
                state = play(answer(state, 1))
                self.assertTrue(state["mistakes"])
            with closing(sqlite3.connect(path)) as db:
                play = Dialogues(db)
                self.assertEqual(play({"action": "next"}), state)
                self.assertEqual(play.daily(today())["title"], state["title"])
                self.assertEqual(play.daily(today())["completed"], 0)
                state = play(answer(state, 0))
                done = play(answer(state, 0))
                self.assertEqual(done["score"], 2)
            with closing(sqlite3.connect(path)) as db:
                play = Dialogues(db)
                self.assertEqual(play({"action": "start", "key": "hotel"}), done)
                self.assertEqual(play.daily(today())["completed"], 1)
            self.assertEqual(self.play.daily(today())["completed"], 0)
            self.assertFalse(any(item["active"] for item in self.play()["scenarios"]))

    def test_bad_requests_and_outdated_buttons_do_not_change_state(self):
        start = self.play({"action": "next"})
        for payload in [False, [], {}, {"action": []}, {"action": "start", "key": []},
                        {"action": "start", "key": "unknown"}, {"action": "next", "key": "hotel"},
                        replay(start), {**answer(start, 0), "score": 3},
                        *[answer(start, x) for x in (True, -1, 3, "1", [], 1.5, None)]]:
            with self.subTest(payload=payload), self.assertRaises(ValueError):
                self.play(payload)
        self.assertEqual(self.play({"action": "next"}), start)
        changed = self.play(answer(start, 0))
        with self.assertRaises(ValueError):
            self.play(answer(start, 1))
        self.assertEqual(self.play({"action": "start", "key": "hotel"}), changed)

    def test_daily_unique_completions_score_and_atomic_record(self):
        state = self.play({"action": "next"})
        state = self.play(answer(state, 0))
        state = self.play(answer(state, 1))
        last = answer(state, 1)
        with patch("service.dialogues.record", side_effect=RuntimeError), self.assertRaises(RuntimeError):
            self.play(last)
        self.assertEqual(self.play({"action": "next"}), state)
        done = self.play(last)
        self.assertEqual(done["score"], 3)
        with self.assertRaises(ValueError):
            self.play(last)
        self.assertEqual(self.play.daily(today()), {
            "total": 8, "completed": 1, "title": SCENARIOS["restaurant"]["title"]})
        state = self.play(replay(done))
        for picked in [1, 0, 1, 1]:
            state = self.play(answer(state, picked))
        self.assertTrue(state["done"])
        self.assertEqual(self.play.daily(today())["completed"], 1)
        row = self.db.execute("select area,item,attempts,correct from activity").fetchone()
        self.assertEqual(row, ("dialogues", "hotel", 2, 1))
        self.assertEqual(self.play.daily("2099-01-01")["completed"], 0)
        self.assertEqual(self.play({"action": "next"})["key"], "restaurant")
