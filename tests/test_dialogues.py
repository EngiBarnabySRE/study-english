import sqlite3
import tempfile
import unittest
from contextlib import closing
from pathlib import Path
from unittest.mock import patch

from service.activity import today
from service.dialogues import Dialogues, LEVELS, SCENARIOS


def opened(db):
    """The library creates the preferences in a real profile."""
    db.execute("create table if not exists preferences(key text primary key, value integer not null)")
    return Dialogues(db)


def answer(session, picked):
    return {"action": "answer", "key": session["key"], "token": session["token"], "picked": picked}


def replay(session):
    return {"action": "restart", "key": session["key"], "token": session["token"]}


SHORT = ("hotel", "restaurant", "appointment", "meet", "rent", "call", "interview", "salary")


class DialogueTests(unittest.TestCase):
    def setUp(self):
        self.db = sqlite3.connect(":memory:")
        self.addCleanup(self.db.close)
        self.play = opened(self.db)

    def test_short_ones_all_branches_all_mistakes_and_replay(self):
        for key in SHORT:
            scene = SCENARIOS[key]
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

    def test_every_long_conversation_is_whole(self):
        self.assertEqual(len(SCENARIOS), 80)
        for level, steps in zip(LEVELS, (5, 6, 7, 8)):
            scenes = [s for s in SCENARIOS.values() if s["level"] == level]
            self.assertEqual(len(scenes), 20)
            for scene in scenes:
                if scene["key"] not in SHORT:
                    with self.subTest(scenario=scene["key"]):
                        self.check_scene(scene, steps)

    def test_the_longest_reply_is_not_a_clue(self):
        for level in LEVELS:
            longest = []
            for scene in SCENARIOS.values():
                if scene["level"] != level or scene["key"] in SHORT:
                    continue
                for node in scene["nodes"].values():
                    good = [c for c in node["choices"] if "next" in c or "end" in c]
                    if len(good) == 1:
                        longest.append(max(node["choices"], key=lambda c: len(c["say"])) is good[0])
            self.assertLess(sum(longest) / len(longest), .5, level)

    def check_scene(self, scene, steps):
        nodes, visited, endings = scene["nodes"], set(), set()
        self.assertTrue(all(scene[k] for k in ("title", "goal", "role", "icon")))

        def walk(name, passed):
            visited.add(name)
            for choice in nodes[name]["choices"]:
                if "next" in choice:
                    walk(choice["next"], passed + 1)
                elif "end" in choice:
                    endings.add(choice["end"])
                    self.assertGreaterEqual(passed + 1, steps)
                    self.assertLessEqual(passed + 1, steps + 1)
        walk("start", 0)
        self.assertEqual(visited, set(nodes))
        self.assertGreaterEqual(len(endings), 2)
        forks = 0
        for node in nodes.values():
            self.assertTrue(node["line"] and node["task"] and node["hint"])
            good = [c for c in node["choices"] if "next" in c or "end" in c]
            self.assertTrue(good and len(good) < len(node["choices"]) <= 3)
            self.assertEqual(len({c["say"] for c in node["choices"]}), len(node["choices"]))
            self.assertTrue(all(c["say"] and c["why"] for c in node["choices"]))
            self.assertFalse(any(mark in text for c in node["choices"]
                                 for text in c.values() for mark in (" | ", " > ")))
            forks += len(good) > 1
        self.assertGreaterEqual(forks, 2)

    def pass_through(self, key):
        """Give the last good reply on every step and return the finished conversation."""
        state = self.play({"action": "start", "key": key})
        while not state["done"]:
            left = state["total"]
            node = next(n for n in SCENARIOS[key]["nodes"].values() if n["line"] == state["line"])
            good = [i for i, c in enumerate(node["choices"]) if "next" in c or "end" in c]
            state = self.play(answer(state, good[-1]))
            self.assertLessEqual(state["total"], left)
        self.assertEqual(state["total"], len(state["history"]))
        self.assertEqual(state["score"], state["total"])
        return state

    def test_the_plan_follows_the_level(self):
        menu = self.play()
        self.assertEqual((menu["level"], menu["next"]), ("A1", "a1_class"))
        for value, level in ((2, "B1"), (5, "B2"), (1, "A2")):
            self.db.execute("insert or replace into preferences values('start_level',?)", (value,))
            menu = self.play()
            self.assertEqual(menu["level"], level)
            self.assertEqual(SCENARIOS[menu["next"]]["level"], level)
        # A short conversation is resumed first, but it does not change the level. A long one does.
        self.play({"action": "start", "key": "salary"})
        self.assertEqual((self.play()["next"], self.play()["level"]), ("salary", "A2"))
        for scene in [s for s in SCENARIOS.values() if s["level"] == "B2"]:
            self.pass_through(scene["key"])
        menu = self.play()
        self.assertEqual((menu["level"], menu["next"]), ("B2", "a1_class"))
        self.pass_through("b1_trip")
        self.assertEqual(self.play()["next"], "b1_firstday")
        for scene in SCENARIOS.values():
            if scene["level"] != "B2" and scene["key"] != "b1_trip":
                self.pass_through(scene["key"])
        self.assertTrue(all(item["completed"] for item in self.play()["scenarios"]))
        self.assertEqual(self.play()["next"], next(iter(SCENARIOS)))
        self.assertEqual(self.play.daily(today())["completed"], 80)

    def test_resume_after_exit_and_isolation(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "sets.sqlite"
            with closing(sqlite3.connect(path)) as db:
                play = opened(db)
                start = play({"action": "start", "key": "hotel"})
                state = play(answer(start, 2))
                state = play(answer(state, 1))
                self.assertTrue(state["mistakes"])
            with closing(sqlite3.connect(path)) as db:
                play = opened(db)
                self.assertEqual(play({"action": "next"}), state)
                self.assertEqual(play.daily(today())["title"], state["title"])
                self.assertEqual(play.daily(today())["completed"], 0)
                state = play(answer(state, 0))
                done = play(answer(state, 0))
                self.assertEqual(done["score"], 2)
            with closing(sqlite3.connect(path)) as db:
                play = opened(db)
                self.assertEqual(play({"action": "start", "key": "hotel"}), done)
                self.assertEqual(play.daily(today())["completed"], 1)
            self.assertEqual(self.play.daily(today())["completed"], 0)
            self.assertFalse(any(item["active"] for item in self.play()["scenarios"]))

    def test_bad_requests_and_outdated_buttons_do_not_change_state(self):
        start = self.play({"action": "start", "key": "hotel"})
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
        state = self.play({"action": "start", "key": "hotel"})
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
            "total": 80, "completed": 1, "title": SCENARIOS["a1_class"]["title"]})
        state = self.play(replay(done))
        for picked in [1, 0, 1, 1]:
            state = self.play(answer(state, picked))
        self.assertTrue(state["done"])
        self.assertEqual(self.play.daily(today())["completed"], 1)
        row = self.db.execute("select area,item,attempts,correct from activity").fetchone()
        self.assertEqual(row, ("dialogues", "hotel", 2, 1))
        self.assertEqual(self.play.daily("2099-01-01")["completed"], 0)
        self.assertEqual(self.play({"action": "next"})["key"], "a1_class")
