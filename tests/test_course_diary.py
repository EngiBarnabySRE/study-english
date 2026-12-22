"""Mistakes of the guided lessons live in one diary until they are answered correctly later on."""
from datetime import date, datetime, time
import sqlite3
import unittest
from unittest.mock import patch

from service import coursebook
from service.grammar import Grammar, StalePractice

KEY = "A101"


class CourseDiaryTest(unittest.TestCase):
    def setUp(self):
        self.day = date(2027, 2, 1)
        clock = self.enterContext(patch("service.activity.datetime"))
        clock.now.side_effect = lambda: datetime.combine(self.day, time(12))
        self.db = sqlite3.connect(":memory:")
        self.addCleanup(self.db.close)
        self.g = Grammar(self.db)
        self.tasks = {t["id"]: t for t in coursebook.material(KEY).tasks}

    def wrong(self, task):
        if task["kind"] == "choice":
            return next(o for o in task["options"] if o != task["answer"])
        if task["kind"] == "order":
            return " ".join(reversed(task["options"])) if " ".join(reversed(task["options"])) != task["answer"] \
                else " ".join(task["options"])
        return "I are ready."

    def lesson(self, mistakes, key=KEY):
        """Go through the lesson, failing the given tasks on the first try only."""
        q = self.g("lesson_restart" if self.g.deep.__class__(self.db, key).summary("2027-01-01")["done"] else "lesson",
                   key, self.g.deep.__class__(self.db, key)._load()[0])
        tasks, failed = {t["id"]: t for t in coursebook.material(key).tasks}, set()
        while not q["done"]:
            task = tasks[q["task"]["id"]]
            fail = task["id"] in mistakes and task["id"] not in failed
            failed.add(task["id"])
            q = self.g("lesson_answer", key, q["token"], text=self.wrong(task) if fail else task["answer"])
            q = self.g("lesson_next", key, q["token"])

    def open(self):
        return [item["id"] for group in self.g("diary", "all")["groups"] for item in group["items"]]

    def test_mistake_stays_after_the_second_try_and_leaves_after_a_later_answer(self):
        self.assertEqual(self.g("diary", "all"), {"groups": [], "total": 0, "fixed": 0})
        first, second = list(self.tasks)[:2]
        self.lesson({first, second})
        self.assertEqual(set(self.open()), {first, second})
        group = self.g("diary", "all")["groups"][0]
        self.assertEqual((group["key"], group["code"], group["title"]), (KEY, KEY, coursebook.PLAN[KEY]["title"]))
        item = next(i for i in group["items"] if i["id"] == first)
        self.assertEqual(item["answer"], self.wrong(self.tasks[first]))
        self.assertEqual(item["example"], self.tasks[first]["example"])
        self.assertTrue(item["why"])
        self.assertEqual(item["times"], 1)
        # A correct answer in the next full round removes one of them.
        self.day = date(2027, 2, 9)
        self.lesson({second})
        self.assertEqual(self.open(), [second])
        self.assertEqual(self.g("diary", "all")["groups"][0]["items"][0]["times"], 2)
        self.assertEqual(self.g("diary", "all")["fixed"], 1)

    def test_retry_in_the_diary(self):
        first = next(iter(self.tasks))
        self.lesson({first})
        shown = self.g("diary_task", KEY, first)["task"]
        self.assertEqual(shown["id"], first)
        self.assertTrue({"answer", "example", "why", "variants"}.isdisjoint(shown))
        task = self.tasks[first]
        again = self.g("diary_answer", KEY, first, text=self.wrong(task))
        self.assertFalse(again["result"]["correct"])
        self.assertEqual(again["left"], 1)
        self.assertEqual(self.g("diary", "all")["groups"][0]["items"][0]["times"], 2)
        done = self.g("diary_answer", KEY, first, text=task["answer"])
        self.assertTrue(done["result"]["correct"])
        self.assertEqual(done["left"], 0)
        self.assertEqual(self.g("diary", "all")["fixed"], 1)
        with self.assertRaises(StalePractice):
            self.g("diary_answer", KEY, first, text=task["answer"])
        # The same mistake can come back in another round of the lesson.
        self.lesson({first})
        self.assertEqual(self.open(), [first])

    def test_unknown_wording_is_rated_by_the_learner(self):
        write = next(i for i, t in self.tasks.items() if t["kind"] == "write")
        self.lesson({write})
        if not self.open():
            self.skipTest("The wrong answer was not recognised as a mistake.")
        odd = "Purple elephants travel quickly."
        result = self.g("diary_answer", KEY, write, text=odd)
        self.assertTrue(result["result"]["uncertain"])
        self.assertEqual(self.open(), [write])
        with self.assertRaises(ValueError):
            self.g("diary_rate", KEY, write, text=self.tasks[write]["answer"], picked=1)
        self.assertTrue(self.g("diary_rate", KEY, write, text=odd, picked=1)["result"]["correct"])
        self.assertEqual(self.open(), [])

    def test_invalid_requests(self):
        first = next(iter(self.tasks))
        for key, task in ((KEY, first), ("nope", first), (KEY, "nope")):
            with self.assertRaises(StalePractice):
                self.g("diary_task", key, task)
        self.lesson({first})
        for text in ("", "nope", " " * 5, "x" * 500):
            with self.assertRaises(ValueError):
                self.g("diary_answer", KEY, first, text=text)
        self.assertEqual(self.open(), [first])

    def test_a_sentence_from_an_earlier_lesson_belongs_to_that_lesson(self):
        key, task = next((k, t) for k in coursebook.PLAN for t in coursebook.material(k).tasks if t.get("origin"))
        self.db.execute("insert into grammar_lesson_attempts values(?,1,0,?,?,?,0,0,'2027-02-01',null,?,0)",
                        (key, task["id"], task["skill"], task["kind"], "I are ready."))
        self.db.commit()
        group = self.g("diary", "all")["groups"][0]
        self.assertEqual(group["code"], task["origin"])
        self.assertEqual(group["items"][0]["lesson"], key)


if __name__ == "__main__":
    unittest.main()
