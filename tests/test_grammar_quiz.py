"""Tests of the units and the quick check that counts a familiar lesson as passed."""
from datetime import date, datetime, time, timedelta
from pathlib import Path
import sqlite3
import tempfile
import unittest
from unittest.mock import patch

from fastapi.testclient import TestClient

from service import coursebook as book
from service.grammar import Grammar, StalePractice
from service.main import Settings, create
from service.remember_tasks import public

UNIT = "A1-1"
ODD = "Purple elephants travel quickly."


class QuestionsTest(unittest.TestCase):
    def test_two_new_questions_for_every_lesson(self):
        seen = {}
        for key in book.PLAN:
            material = book.material(key)
            with self.subTest(key=key):
                self.assertEqual([t["kind"] for t in material.tests], ["choice", "write"])
                old = {tuple(book.forms(t["example"])) for t in material.tasks + sum(material.reviews, [])}
                for t in material.tests:
                    self.assertFalse({"answer", "variants", "example", "why"}.intersection(public(t)))
                    self.assertTrue(t["context"] and t["why"])
                    self.assertNotIn(tuple(book.forms(t["example"])), old)
                    self.assertNotIn(t["example"], seen, seen.get(t["example"]))
                    seen[t["example"]] = t["id"]
                    if t["kind"] == "choice":
                        self.assertEqual(t["prompt"].count("___"), 1)
                        self.assertEqual(len(set(t["options"])), 3)
                        self.assertEqual([o for o in t["options"] if material.check(t, o)["correct"]], [t["answer"]])
                    else:
                        for variant in t["variants"]:
                            self.assertTrue(material.check(t, variant)["correct"], variant)
        self.assertEqual(len(seen), 210)

    def test_every_block_mixes_its_lessons(self):
        from service.grammar_quiz import check_round, unit_round
        for block, keys in book.BLOCKS.items():
            with self.subTest(block=block):
                first, again = unit_round(block, 0), unit_round(block, 1)
                self.assertEqual(first, unit_round(block, 0))
                self.assertNotEqual(first, again)
                for queue in (first, again):
                    self.assertEqual(sorted(k for k, _ in queue[:5]), sorted(keys))
                    self.assertEqual(sorted(k for k, _ in queue[5:]), sorted(keys))
                    self.assertTrue(all(a[0] != b[0] for a, b in zip(queue, queue[1:])))
        for key in book.PLAN:
            halves = [{task for _, task in check_round(key, i)} for i in range(2)]
            self.assertEqual([len(h) for h in halves], [5, 5])
            self.assertFalse(halves[0] & halves[1])

    def test_a_broken_question_is_refused(self):
        good = ["Мы дома.", "We [are] at home.", "is", "am", "We и are."]
        self.assertEqual(book.test_task("A101", 1, good)["answer"], "are")
        for row in (good[:3] + good[4:], good[:-1] + [""], [""] + good[1:], good[:1] + ["We are at home."] + good[2:]):
            with self.subTest(row=row), self.assertRaises(ValueError):
                book.test_task("A101", 1, row)
        with self.assertRaises(ValueError):
            book.test_task("A101", 2, good)


class QuizTest(unittest.TestCase):
    def setUp(self):
        self.day = date(2027, 2, 1)
        clock = self.enterContext(patch("service.activity.datetime"))
        clock.now.side_effect = lambda: datetime.combine(self.day, time(12))
        self.db = sqlite3.connect(":memory:")
        self.addCleanup(self.db.close)
        self.g = Grammar(self.db)

    @staticmethod
    def task(q):
        return next(t for key in book.PLAN if key[:2] == "A1" for t in book.material(key).tasks + book.material(key).tests
                    if t["id"] == q["task"]["id"])

    def play(self, key, wrong=(), action="quiz", token=""):
        """Answer the whole round. `wrong` holds the positions of the mistakes."""
        q = self.g(action, key, token)
        while not q["done"]:
            task = self.task(q)
            text = task["answer"]
            if q["index"] in wrong:
                text = next(o for o in task["options"] if o != text) if task["kind"] == "choice" else ODD
            q = self.g("quiz_answer", key, q["token"], text=text)
            if q["result"].get("uncertain"):
                q = self.g("quiz_rate", key, q["token"], picked=0)
            self.assertEqual(q["result"]["correct"], q["index"] not in wrong)
            q = self.g("quiz_next", key, q["token"])
        return q

    def test_a_unit_test_shows_weak_topics_and_fills_the_diary(self):
        done = self.play(UNIT, {0, 7})
        self.assertEqual((done["right"], done["total"], done["best"], done["passed"]), (8, 10, 8, True))
        self.assertEqual([t["key"] for t in done["topics"]], book.BLOCKS[UNIT])
        self.assertEqual(sum(t["right"] for t in done["topics"]), 8)
        notes = [n for t in done["topics"] for n in t["notes"]]
        self.assertEqual(len(notes), 2)
        for note in notes:
            self.assertTrue(note["example"] and note["why"] and note["answer"] and note["context"])
            self.assertNotIn("Сверь смысл", note["why"])
        self.assertEqual(self.db.execute("select sum(attempts),sum(correct) from activity where area='grammar'").fetchone(),
                         (10, 8))
        # The test never counts a lesson as passed and does not change what comes next.
        index = self.g()
        self.assertEqual((index["solved"], index["next"]), (0, "A101"))
        self.assertTrue(all(item["progress"] is None for item in index["lessons"]))
        self.assertEqual(index["tests"], {UNIT: dict(index=10, total=10, active=False, best=8, passed=True)})
        self.assertEqual(self.g.course("2027-02-01")["tests"], 1)
        diary = self.g("diary", "all")
        self.assertEqual({i["id"] for group in diary["groups"] for i in group["items"]}, {n["id"] for n in notes})
        self.assertEqual(self.g.course("2027-02-01")["errors"], 2)
        item = diary["groups"][0]["items"][0]
        task = next(t for t in book.material(item["lesson"]).tests if t["id"] == item["id"])
        fixed = self.g("diary_answer", item["lesson"], item["id"], text=task["answer"])
        self.assertTrue(fixed["result"]["correct"])
        self.assertEqual(self.g("diary", "all")["total"], 1)

    def test_another_round_keeps_the_best_result(self):
        done = self.play(UNIT, {1})
        self.assertEqual(self.g("quiz", UNIT), done)
        again = self.play(UNIT, {0, 1, 2}, "quiz_again", done["token"])
        self.assertEqual((again["right"], again["best"], again["passed"]), (7, 9, False))
        self.assertTrue(self.g()["tests"][UNIT]["passed"])
        with self.assertRaises(StalePractice):
            self.g("quiz_again", UNIT, done["token"])
        clean = self.play(UNIT, (), "quiz_again", again["token"])
        self.assertEqual((clean["right"], clean["best"]), (10, 10))
        self.assertTrue(all(not t["notes"] for t in clean["topics"]))

    def test_a_round_resumes_and_refuses_old_answers(self):
        q = self.g("quiz", UNIT)
        self.assertFalse({"answer", "variants", "example", "why"}.intersection(q["task"]))
        self.assertEqual(self.g("quiz", UNIT), q)
        for bad in ("", " ", "nope", "x" * 500):
            with self.assertRaises(ValueError):
                self.g("quiz_answer", UNIT, q["token"], text=bad)
        for action in ("quiz_next", "quiz_again", "quiz_rate"):
            with self.assertRaises(StalePractice):
                self.g(action, UNIT, q["token"], picked=1)
        saved = self.g("quiz_answer", UNIT, q["token"], text=self.task(q)["answer"])
        self.assertEqual(Grammar(self.db)("quiz", UNIT), saved)
        for token in (q["token"], saved["token"], ""):
            with self.assertRaises(StalePractice):
                self.g("quiz_answer", UNIT, token, text=self.task(q)["answer"])
        following = self.g("quiz_next", UNIT, saved["token"])
        self.assertEqual((following["index"], following["right"]), (1, 1))
        with self.assertRaises(StalePractice):
            self.g("quiz_next", UNIT, saved["token"])
        self.assertEqual(self.g()["tests"][UNIT], dict(index=1, total=10, active=True, best=None, passed=False))
        self.assertEqual(self.db.execute("select count(*) from grammar_lesson_attempts").fetchone()[0], 1)
        for key in ("A1-9", "nope", ""):
            with self.assertRaises(ValueError):
                self.g("quiz", key)

    def test_an_ordinary_mistake_is_marked_without_the_learner(self):
        q = self.g("quiz", UNIT)
        while self.task(q)["kind"] == "choice":
            q = self.g("quiz_answer", UNIT, q["token"], text=self.task(q)["answer"])
            q = self.g("quiz_next", UNIT, q["token"])
        words = self.task(q)["answer"].split()
        place = next(i for i, w in enumerate(words) if w.lower() in ("am", "is", "are", "isn't", "aren't", "i'm"))
        text = " ".join(words[:place] + ["were"] + words[place + 1:])
        shown = self.g("quiz_answer", UNIT, q["token"], text=text)
        self.assertFalse(shown["result"]["correct"])
        self.assertFalse(shown["result"].get("uncertain"))
        self.assertIn("were", shown["result"]["why"])
        with self.assertRaises(StalePractice):
            self.g("quiz_rate", UNIT, shown["token"], picked=1)

    def test_the_learner_rates_an_unknown_wording(self):
        q = self.g("quiz", "A101")
        shown = self.g("quiz_answer", "A101", q["token"], text=ODD)
        self.assertTrue(shown["result"]["uncertain"])
        self.assertIn("отметь", shown["result"]["why"])
        self.assertEqual(self.db.execute("select count(*) from grammar_lesson_attempts").fetchone()[0], 0)
        with self.assertRaises(StalePractice):
            self.g("quiz_next", "A101", shown["token"])
        for bad in (None, 2, True, "1"):
            with self.assertRaises(ValueError):
                self.g("quiz_rate", "A101", shown["token"], picked=bad)
        rated = self.g("quiz_rate", "A101", shown["token"], picked=1)
        self.assertTrue(rated["result"]["correct"])
        self.assertFalse(rated["result"]["uncertain"])
        self.assertNotIn("отметь", rated["result"]["why"])
        with self.assertRaises(StalePractice):
            self.g("quiz_rate", "A101", rated["token"], picked=0)
        self.assertEqual(self.g("quiz_next", "A101", rated["token"])["right"], 1)

    def test_the_check_counts_a_known_lesson(self):
        done = self.play("A101", {2})
        self.assertEqual((done["right"], done["total"], done["passed"], done["due"]), (4, 5, True, "2027-02-08"))
        index = self.g()
        self.assertEqual((index["solved"], index["next"]), (1, "A102"))
        progress = index["lessons"][0]["progress"]
        self.assertTrue(progress["passed"])
        self.assertFalse(progress["started"] or progress["ready"])
        self.assertEqual(index["tests"], {})
        with self.assertRaises(StalePractice):
            self.g("quiz_again", "A101", done["token"])
        # The review comes in a week and then follows the usual steps.
        self.day += timedelta(days=7)
        self.assertEqual(self.g()["due"], 1)
        q = self.g("lesson_review", "A101")
        self.assertEqual(q["total"], 2)
        answers = {t["id"]: t["answer"] for pair in book.material("A101").reviews for t in pair}
        while not q["done"]:
            q = self.g("lesson_answer", "A101", q["token"], text=answers[q["task"]["id"]])
            q = self.g("lesson_next", "A101", q["token"])
        self.assertEqual((q["step"], q["due"]), (3, "2027-02-22"))

    def test_the_lesson_can_still_be_taken_after_the_check(self):
        self.play("A101")
        q = self.g("lesson", "A101")
        self.assertEqual(q["index"], 0)
        self.assertTrue(q["passed"])
        self.assertEqual(q["due"], "2027-02-08")

    def test_a_failed_check_leaves_the_lesson_untouched(self):
        done = self.play("A101", {0, 1})
        self.assertEqual((done["passed"], done["due"]), (False, None))
        self.assertEqual(self.g()["solved"], 0)
        first = {n["id"] for n in done["topics"][0]["notes"]}
        q = self.g("quiz_again", "A101", done["token"])
        self.assertNotIn(q["task"]["id"], first)
        self.g("lesson", "A101")
        for action, key in (("quiz_again", "A101"), ("quiz", "A102")):
            if key == "A102":
                self.g("lesson", key)
            with self.assertRaises(StalePractice):
                self.g(action, key, done["token"])

    def test_a_lesson_started_meanwhile_keeps_its_own_progress(self):
        q = self.g("quiz", "A101")
        self.g("lesson", "A101")
        while not q["done"]:
            q = self.g("quiz_answer", "A101", q["token"], text=self.task(q)["answer"])
            q = self.g("quiz_next", "A101", q["token"])
        self.assertIsNone(q["due"])
        lesson = self.g()["lessons"][0]["progress"]
        self.assertTrue(lesson["started"])
        self.assertFalse(lesson["passed"])

    def test_http(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        with TestClient(create(Settings(Path(tmp.name), "", "", frozenset(), demo=True))) as client:
            def post(status=200, **body):
                response = client.post("/api/grammar", json=body)
                self.assertEqual(response.status_code, status, response.text)
                return response.json()
            q = post(action="quiz", key=UNIT)
            post(422, action="quiz_answer", key=UNIT, token=q["token"], text="nope")
            answer = post(action="quiz_answer", key=UNIT, token=q["token"], text=self.task(q)["answer"])
            post(409, action="quiz_answer", key=UNIT, token=q["token"], text=self.task(q)["answer"])
            post(422, action="quiz", key="Z9")
            self.assertEqual(client.get("/api/today").json()["daily"], {"grammar": 1})
            self.assertEqual(post(action="quiz", key=UNIT), answer)


if __name__ == "__main__":
    unittest.main()
