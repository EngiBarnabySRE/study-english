"""Detailed grammar uses the same profile and API, with its own durable clock."""
from datetime import date, datetime, time, timedelta
from pathlib import Path
import sqlite3
import tempfile
import unittest
from unittest.mock import patch

from fastapi.testclient import TestClient

from service.grammar import Grammar, StalePractice
from service.grammar_lesson import KEY
from service.main import Settings, create
from service import coursebook

LESSON = coursebook.material(KEY)
# The lesson ends with a passive about people who left. This is the same sentence without `are`.
SLIP = "They thought to have left the city."


def answer_for(state):
    source = (task for pair in LESSON.reviews for task in pair) if state["review"] else LESSON.tasks
    return next(t["answer"] for t in source if t["id"] == state["task"]["id"])


class DetailedGrammarTest(unittest.TestCase):
    def setUp(self):
        self.day = date(2027, 2, 1)
        clock = self.enterContext(patch("service.activity.datetime"))
        clock.now.side_effect = lambda: datetime.combine(self.day, time(12))
        self.db = sqlite3.connect(":memory:")
        self.addCleanup(self.db.close)
        self.grammar = Grammar(self.db)

    def answer(self, q, text=None):
        return self.grammar("lesson_answer", KEY, q["token"], text=answer_for(q) if text is None else text)

    def entry(self):
        return next(item for item in self.grammar()["lessons"] if item["key"] == KEY)

    def advance(self, q):
        return self.grammar("lesson_next", KEY, q["token"])

    def finish(self, q):
        for _ in range(2 * len(LESSON.tasks) + 1):
            if q["done"]:
                return q
            feedback = q if "result" in q else self.answer(q)
            self.assertTrue(feedback["result"]["correct"])
            q = self.advance(feedback)
        self.fail("A lesson should allow at most one retry per task")

    def test_public_view_validation_reopening_and_tokens(self):
        g = self.grammar
        self.assertIsNone(self.entry()["progress"])
        with self.assertRaises(ValueError):
            g("lesson", "past_simple")
        with self.assertRaises(StalePractice):
            g("lesson_review", KEY)
        q = g("lesson", KEY)
        self.assertFalse(q["done"])
        self.assertEqual(q["index"], 0)
        self.assertEqual(q["total"], len(LESSON.tasks))
        self.assertRegex(q["token"], r"^[0-9a-f]{16}$")
        self.assertEqual(g("lesson", KEY), q)
        self.assertNotIn("result", q)
        self.assertNotIn("recap", q)
        self.assertFalse({"answer", "example", "why", "accept", "mistakes"}.intersection(q["task"]))
        self.assertNotIn("token", self.entry()["progress"])
        self.assertEqual(g()["continueKey"], KEY)
        for invalid in ("", "   ", "x" * 401, "not an option"):
            with self.assertRaises(ValueError):
                self.answer(q, invalid)
        with self.assertRaises(StalePractice):
            self.advance(q)
        with self.assertRaises(StalePractice):
            g("lesson_restart", KEY, q["token"])
        other = sqlite3.connect(":memory:")
        self.addCleanup(other.close)
        fresh = Grammar(other)
        fresh("lesson", KEY)
        with self.assertRaises(StalePractice):
            fresh("lesson_answer", KEY, q["token"], text=answer_for(q))
        self.assertNotIn("result", fresh("lesson", KEY))
        with patch("service.grammar_lesson.record", side_effect=RuntimeError):
            with self.assertRaises(RuntimeError):
                self.answer(q)
        self.assertEqual(g("lesson", KEY), q)
        saved = self.answer(q)
        self.assertEqual(saved["result"]["answer"], answer_for(q))
        self.assertNotEqual(saved["token"], q["token"])
        for old in (saved, q):
            with self.assertRaises(StalePractice):
                self.answer(old)
        self.assertEqual(Grammar(self.db)("lesson", KEY), saved)
        self.assertEqual(self.advance(saved)["index"], 1)
        with self.assertRaises(StalePractice):
            self.advance(saved)
        self.assertEqual(self.db.execute("select count(*) from grammar_lesson_attempts").fetchone()[0], 1)

    def test_single_error_round_and_first_attempt_statistics(self):
        g = self.grammar
        q = g("lesson", KEY)
        original = q["total"]
        missed = []
        for i in range(original):
            self.assertFalse(q["retry"])
            if q["task"]["kind"] == "order":
                with self.assertRaises(ValueError):
                    self.answer(q, "I remember")
            if i in (0, original - 1):
                missed.append(q["task"]["id"])
                answer = next((opt for opt in q["task"]["options"] if opt != answer_for(q)), SLIP)
                saved = self.answer(q, answer)
                self.assertFalse(saved["result"]["correct"])
            else:
                saved = self.answer(q)
            q = self.advance(saved)
        self.assertTrue(q["retry"])
        self.assertEqual(q["total"], original + 2)
        self.assertEqual(q["task"]["id"], missed[0])
        self.assertEqual(q["remainingErrors"], 2)
        q = self.advance(self.answer(q))
        self.assertEqual(q["task"]["id"], missed[1])
        done = self.advance(self.answer(q, SLIP))
        self.assertTrue(done["done"] and done["passed"])
        self.assertEqual(done["index"], done["total"])
        self.assertNotIn("task", done)
        self.assertNotIn("result", done)
        self.assertEqual(done["errors"], 2)
        self.assertEqual(done["remainingErrors"], 1)
        self.assertEqual([n["id"] for n in done["recap"]["notes"]], missed)
        self.assertEqual([n["fixed"] for n in done["recap"]["notes"]], [True, False])
        self.assertEqual(done["recap"]["kinds"]["write"], {"right": 11, "total": 12})
        self.assertEqual(sum(s["total"] for s in done["stats"].values()), original)
        self.assertEqual(sum(s["right"] for s in done["stats"].values()), original - 2)
        self.assertEqual(Grammar(self.db)("lesson", KEY), done)
        self.assertEqual(self.db.execute("select sum(attempts),sum(correct) from activity where area='grammar'").fetchone(),
                         (original + 2, original - 1))
        summary = g()
        self.assertEqual(summary["solved"], 1)
        self.assertTrue(self.entry()["progress"]["passed"])

    def test_review_intervals_reset_new_material_and_replay(self):
        g = self.grammar
        done = self.finish(g("lesson", KEY))
        self.assertEqual(done["due"], "2027-02-02")
        self.assertEqual(done["step"], 0)
        with self.assertRaises(StalePractice):
            g("lesson_review", KEY)
        self.day += timedelta(days=2)
        self.assertEqual(g()["due"], 1)
        self.assertEqual(g()["next"], KEY)
        q = g("lesson_review", KEY)
        self.assertEqual(q, g("lesson_review", KEY))
        self.assertEqual(q["total"], 2)
        self.assertTrue(q["review"])
        q = self.advance(self.answer(q))
        self.assertFalse(g.deep.practiced(self.day.isoformat()))
        done = self.finish(q)
        self.assertTrue(g.deep.practiced(self.day.isoformat()))
        self.assertTrue(done["review"])
        self.assertEqual(done["due"], "2027-02-06")
        self.assertEqual(done["recent"], [dict(day="2027-02-03", gap=2, right=2, total=2)])
        restarted = g("lesson_restart", KEY, done["token"])
        self.assertTrue(restarted["passed"])
        self.assertFalse(restarted["review"])
        self.assertFalse(restarted["stats"])
        with self.assertRaises(StalePractice):
            g("lesson_restart", KEY, done["token"])
        self.day += timedelta(days=1)
        replay = self.finish(restarted)
        self.assertEqual((replay["due"], replay["step"]), (done["due"], 1))
        self.assertEqual(g()["solved"], 1)
        self.day += timedelta(days=2)
        q = g("lesson_review", KEY)
        failed = q["task"]["id"]
        feedback = self.answer(q, "I forgot to call him.")
        self.assertEqual((feedback["errors"], feedback["uncertain"]), (1, 0))
        retry = self.advance(feedback)
        done = self.finish(retry)
        self.assertEqual((done["step"], done["remainingErrors"]), (0, 0))
        self.assertEqual(done["due"], "2027-02-07")
        self.assertEqual(done["recent"][0], dict(day="2027-02-06", gap=3, right=1, total=2))
        for i, gap in enumerate((1, 3, 7, 14, 30), 1):
            self.day += timedelta(days=gap)
            q = g("lesson_review", KEY)
            if i == 1:
                self.assertNotEqual(q["task"]["id"], failed)
            done = self.finish(q)
            self.assertEqual(done["step"], i)
            self.assertEqual(done["recent"][0]["gap"], gap)
        self.assertEqual(len(done["recent"]), 5)
        self.assertEqual(self.entry()["progress"]["recent"], done["recent"])
        self.assertIsNone(done["due"])
        with self.assertRaises(StalePractice):
            g("lesson_review", KEY)

    def test_unrecognized_translation_counts_as_unverified_not_wrong(self):
        g = self.grammar
        self.finish(g("lesson", KEY))
        self.day += timedelta(days=1)
        self.finish(g("lesson_review", KEY))
        self.day += timedelta(days=3)
        q = g("lesson_review", KEY)
        saved = self.answer(q, "Perhaps that happened.")
        self.assertTrue(saved["result"]["uncertain"])
        self.assertEqual(saved["stats"][q["task"]["skill"]], dict(right=0, total=1))
        self.assertEqual((saved["errors"], saved["uncertain"], saved["remainingErrors"]), (0, 1, 1))
        self.assertIsNone(self.db.execute("select attempts from activity where day=?", (self.day.isoformat(),)).fetchone())
        self.assertIsNone(self.db.execute("select correct from grammar_lesson_attempts where day=?",
                                          (self.day.isoformat(),)).fetchone()[0])
        retry = self.advance(self.answer(self.advance(saved)))
        self.assertTrue(retry["retry"])
        done = self.advance(self.answer(retry, "Perhaps that happened."))
        self.assertEqual((done["errors"], done["uncertain"], done["remainingErrors"]), (0, 1, 1))
        self.assertEqual(done["step"], 1)
        self.assertEqual(done["due"], (self.day + timedelta(days=1)).isoformat())
        self.assertEqual(done["recent"][0]["right"], 1)

    def test_delayed_next_does_not_change_dates(self):
        g = self.grammar
        q = g("lesson", KEY)
        while q["index"] + 1 < q["total"]:
            q = self.advance(self.answer(q))
        saved = self.answer(q)
        self.day += timedelta(days=1)
        done = self.advance(saved)
        self.assertTrue(done["ready"])
        self.assertEqual(done["due"], self.day.isoformat())
        self.assertEqual(g()["due"], 1)
        self.finish(g("lesson_review", KEY))
        self.assertEqual(g()["due"], 0)

    def test_http_restart_and_dashboard(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        cfg = Settings(Path(tmp.name), "", "", frozenset(), demo=True)

        def post(action, q=None, text="", status=200):
            res = client.post("/api/grammar", json=dict(action=action, key=KEY, text=text,
                                                         token=q["token"] if q else ""))
            self.assertEqual(res.status_code, status, res.text)
            return res.json()

        with TestClient(create(cfg)) as client:
            initial = client.get("/api/vocabulary").json()
            q = post("lesson")
            post("lesson_answer", q, "", 422)
            post("lesson_answer", q, "A" * 401, 422)
            saved = post("lesson_answer", q, answer_for(q))
            post("lesson_answer", q, answer_for(q), 409)
            self.assertEqual(initial, client.get("/api/vocabulary").json())
        with TestClient(create(cfg)) as client:
            self.assertEqual(post("lesson"), saved)
            q = post("lesson_next", saved)
            while not q["done"]:
                q = post("lesson_next", post("lesson_answer", q, answer_for(q)))
            self.day += timedelta(days=1)
            self.assertFalse(client.get("/api/today").json()["writingCompleted"])
            q = post("lesson_review")
            q = post("lesson_next", post("lesson_answer", q, answer_for(q)))
            self.assertFalse(client.get("/api/today").json()["writingCompleted"])
            q = post("lesson_next", post("lesson_answer", q, answer_for(q)))
            self.assertTrue(q["done"])
            today = client.get("/api/today").json()
            self.assertTrue(today["writingCompleted"])
            self.assertEqual(today["daily"]["grammar"], 2)
