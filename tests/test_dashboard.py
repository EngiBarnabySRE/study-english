"""Personal plan, Anki history and the weekly Telegram summary on disposable profiles."""
from datetime import date, datetime, timedelta
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from fastapi.testclient import TestClient

from service.activity import record, today
from service import coursebook
from service.main import Settings, create


class DashboardTest(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.cfg = Settings(Path(tmp.name), "", "", frozenset(), demo=True)
        self.app = create(self.cfg)
        self.client = self.enterContext(TestClient(self.app))
        self.profiles = self.app.state.profiles

    def get(self):
        res = self.client.get("/api/today")
        self.assertEqual(res.status_code, 200)
        self.assertEqual(res.headers["cache-control"], "no-store")
        return res.json()

    def post(self, path, **params):
        res = self.client.post("/api/" + path, json=params)
        self.assertEqual(res.status_code, 200, res.text)
        return res.json()

    def profile_call(self, uid, method, *args):
        return self.profiles.worker.submit(self.profiles._run, uid, method, *args).result(timeout=30)

    def on_profile(self, function):
        # Just like the API, run all Anki and SQLite operations on the owning thread.
        return self.profiles.worker.submit(lambda: function(self.profiles.open[1])).result(timeout=30)

    def test_empty_plan_goal_and_profile_isolation(self):
        empty = self.get()
        self.assertEqual(empty["goal"], 3)
        self.assertEqual(empty["streak"], 0)
        self.assertEqual(empty["activeDays"], 0)
        self.assertEqual(empty["trend"], [0] * 7)
        self.assertEqual(empty["forecast"], [0] * 7)
        self.assertEqual(empty["day"], today())
        self.assertEqual(empty["state"]["week"][-1]["date"], empty["day"])
        self.assertTrue(empty["reading"]["title"])
        self.assertEqual((empty["course"]["solved"], empty["course"]["next"]), (0, "A101"))
        self.assertEqual((empty["course"]["tests"], empty["course"]["units"]), (0, 21))
        self.assertTrue(empty["dialogues"]["title"])
        self.assertEqual(empty["drills"], {"errors":0, "modes":[]})
        self.assertEqual(len(empty["calendar"]), 35)
        for i, d in enumerate(reversed(empty["calendar"])):
            self.assertEqual(d, {"day":(date.fromisoformat(empty["day"]) - timedelta(days=i)).isoformat(),
                                 "count":0})
        for invalid in (None, True, "4", 1.5, 0, 6):
            self.assertEqual(self.client.post("/api/today",json={"goal":invalid}).status_code,422)
        for goal in (1, 5):
            changed = self.post("today", goal=goal)
            self.assertEqual(changed["goal"], goal)
            self.assertEqual(changed["state"]["version"], empty["state"]["version"])
        self.post("vocabulary/answer", version=empty["state"]["version"], rating=3)
        task = self.post("drills", action="start", mode="reverse")
        self.post("drills", action="skip", token=task["token"])
        first = self.get()
        self.assertEqual(first["goal"], 5)
        self.assertEqual(first["drills"]["errors"], 1)
        self.assertEqual(first["calendar"][-1]["count"], 2)
        other = self.profile_call(2, "dashboard")
        for key in ("goal", "calendar", "gained", "trend", "drills", "activeDays", "streak"):
            self.assertEqual(other[key], empty[key])
        self.assertEqual(self.profile_call(2, "dashboard", 2)["goal"], 2)
        self.assertEqual(self.get()["goal"], 5)
        self.assertIn("Ответов по карточкам — 0", self.profile_call(2, "report"))

    def test_anki_grades_and_undo_update_calendar_and_growth(self):
        initial = self.get()
        first = self.post("vocabulary/answer", version=initial["state"]["version"], rating=4)
        answered = self.get()
        self.assertEqual(answered["state"]["week"][-1]["reviews"], 1)
        self.assertEqual(answered["week"]["words"], 1)
        self.assertEqual(answered["right"]["words"], 1)
        self.assertEqual(answered["trend"], [0]*6+[1])
        self.assertEqual(answered["gained"], 1)
        self.assertEqual(answered["calendar"][-1]["count"], 1)
        self.assertEqual(answered["streak"], 1)
        self.assertTrue(dict(answered["badges"])["Первый ответ"])
        self.post("vocabulary/undo", version=first["version"])
        undone = self.get()
        for key in ("calendar", "week", "right", "trend", "forecast", "gained", "activeDays", "streak"):
            self.assertEqual(undone[key], initial[key], key)
        self.assertEqual(undone["state"]["seen"], 0)
        self.assertIn("Ответов по карточкам — 0", self.profile_call(1, "report"))
        self.post("vocabulary/answer", version=undone["state"]["version"], rating=1)
        again = self.get()
        self.assertEqual(again["week"]["words"], 1)
        self.assertEqual(again["right"]["words"], 0)
        self.assertEqual(again["gained"], 1)

    def test_forecast_excludes_today_suspended_and_next_week(self):
        self.get()

        def schedule(profile):
            col = profile.col
            ids = col.db.list("select id from cards order by id limit 7")
            for cid, offset in zip(ids, (0, 1, 1, 3, 7, 8, 2), strict=True):
                col.sched.set_due_date([cid], str(offset))
            col.sched.suspend_cards(ids[-1:])

        self.on_profile(schedule)
        next_week = self.get()
        self.assertEqual(next_week["forecast"], [2, 0, 1, 0, 0, 0, 1])
        self.assertEqual(next_week["week"]["words"], 0)
        self.assertEqual(next_week["activeDays"], 0)
        self.assertEqual(next_week["gained"], 0)

    def test_current_streak_weekly_boundaries_and_lifetime_history(self):
        day = date.fromisoformat(self.get()["day"])

        def seed(profile):
            db = profile.library.db
            for ago in (1, 2, 3, 5, 6, 7, 34, 35):
                with patch("service.activity.today", return_value=(day - timedelta(days=ago)).isoformat()), db:
                    record(db, "reading", "sample", True)
                    if ago == 6:
                        record(db, "dialogues", "shop", True)

        self.on_profile(seed)
        yesterday = self.get()
        self.assertEqual(yesterday["streak"], 3)
        self.assertEqual(yesterday["activeDays"], 8)
        self.assertEqual(yesterday["week"]["reading"], 5)
        self.assertEqual(yesterday["week"]["dialogues"], 1)
        self.assertEqual(yesterday["calendar"][0]["count"], 1)
        self.assertEqual([d["count"] for d in yesterday["calendar"][-7:]], [2, 1, 0, 1, 1, 1, 0])
        self.assertEqual(yesterday["daily"], {})
        report = self.profile_call(1, "report")
        for item in ((day-timedelta(days=6)).isoformat(), day.isoformat(), "Дней практики — 5 из 7",
                     "Прочитано текстов — 5", "Завершено диалогов — 1"):
            self.assertIn(item, report)
        self.post("vocabulary/answer", version=yesterday["state"]["version"], rating=3)
        self.assertEqual(self.get()["streak"], 4)

    def test_streak_resets_after_gap_and_retains_achievement(self):
        day = date.fromisoformat(self.get()["day"])

        def past_streak(profile):
            for ago in (8, 7, 6):
                with patch("service.activity.today", return_value=(day - timedelta(days=ago)).isoformat()):
                    with profile.library.db as db:
                        record(db, "grammar", "lesson", True)

        self.on_profile(past_streak)
        old = self.get()
        self.assertEqual(old["streak"], 0)
        self.assertEqual(old["week"]["grammar"], 1)
        self.assertTrue(dict(old["badges"])["Три дня подряд"])

    def test_grammar_and_drills_contribute_once_to_report_even_after_anki_undo(self):
        initial = self.get()
        key = "A101"
        first, second = coursebook.material(key).tasks[:2]
        grammar = self.post("grammar", action="lesson", key=key)
        self.assertEqual(self.get()["activeDays"], 0)
        wrong = next(o for o in first["options"] if o != first["answer"])
        checked = self.post("grammar", action="lesson_answer", key=key, token=grammar["token"], text=wrong)
        stale = self.client.post("/api/grammar", json=dict(action="lesson_answer", key=key,
                                 token=grammar["token"], text=wrong))
        self.assertEqual(stale.status_code, 409)
        following = self.post("grammar", action="lesson_next", key=key, token=checked["token"])
        self.post("grammar", action="lesson_answer", key=key, token=following["token"], text=second["answer"])
        task = self.post("drills", action="start", mode="translate")
        self.post("drills", action="reveal", token=task["token"])
        self.post("drills", action="rate", token=task["token"], correct=True)
        state = self.post("vocabulary/answer", version=initial["state"]["version"], rating=3)
        self.assertEqual(self.get()["calendar"][-1]["count"], 4)
        self.post("vocabulary/undo", version=state["version"])
        result = self.get()
        self.assertEqual(result["calendar"][-1]["count"], 3)
        self.assertEqual(result["daily"], {"grammar":2, "drills":1})
        self.assertEqual(result["week"]["grammar"], 2)
        self.assertEqual(result["right"]["grammar"], 1)
        self.assertEqual(result["course"]["errors"], 1)
        self.assertEqual(result["course"]["next"], key)
        self.assertEqual(result["drills"]["modes"][0]["correct"], 1)
        self.assertEqual(result["streak"], 1)
        self.assertEqual(result["activeDays"], 1)
        report = self.profile_call(1, "report")
        for item in ("Грамматика — 1 из 2 верно", "Тренировка слов — 1 из 1 верно",
                     "Ответов по карточкам — 0", "Дней практики — 1 из 7"):
            self.assertIn(item, report)

    def mark_for_repeat(self, task):
        if task["mode"] == "translate":
            self.post("drills", action="reveal", token=task["token"])
            self.post("drills", action="rate", token=task["token"], correct=False)
        else:
            self.post("drills", action="skip", token=task["token"])

    def test_weekly_report_does_not_reopen_idle_profile(self):
        self.profiles.max_open = 1
        first = self.get()
        self.post("vocabulary/answer", version=first["state"]["version"], rating=3)
        q = self.post("drills", action="quick")
        self.mark_for_repeat(q)
        live = self.profile_call(1, "report")
        self.assertIn("Ответов по карточкам — 1", live)
        self.assertIn("Тренировка слов — 0 из 1", live)
        self.profile_call(2, "dashboard")
        self.assertEqual(list(self.profiles.open), [2])
        self.assertEqual(self.profile_call(1, "report"), live)
        self.assertEqual(list(self.profiles.open), [2])

    @staticmethod
    def finish_review(profile):
        """A known lesson whose review is already due, and the review itself."""
        key, day = "A101", date.fromisoformat(today())
        with patch("service.grammar.today", return_value=(day - timedelta(days=8)).isoformat()):
            q = profile.grammar("quiz", key)
            answers = {t["id"]: t["answer"] for t in coursebook.material(key).tasks}
            while not q["done"]:
                q = profile.grammar("quiz_answer", key, q["token"], text=answers[q["task"]["id"]])
                q = profile.grammar("quiz_next", key, q["token"])
        q = profile.grammar("lesson_review", key)
        answers = {t["id"]: t["answer"] for pair in coursebook.material(key).reviews for t in pair}
        while not q["done"]:
            q = profile.grammar("lesson_answer", key, q["token"], text=answers[q["task"]["id"]])
            q = profile.grammar("lesson_next", key, q["token"])

    def test_short_training_and_written_recall_count_for_today(self):
        first = self.get()
        self.assertFalse(first["drillCompleted"] or first["writingCompleted"])
        self.post("vocabulary/answer", version=first["state"]["version"], rating=3)
        q = self.post("drills", action="quick")
        self.assertEqual(q["total"], 1)
        self.assertEqual(self.post("drills", action="quick", resume=True), q)
        self.mark_for_repeat(q)
        self.assertTrue(self.get()["drillCompleted"])
        self.assertFalse(self.get()["writingCompleted"])
        self.on_profile(self.finish_review)
        self.assertTrue(self.get()["writingCompleted"])
        tomorrow = (date.fromisoformat(first["day"]) + timedelta(days=1)).isoformat()
        with patch("service.dashboard.today", return_value=tomorrow):
            later = self.get()
            self.assertFalse(later["drillCompleted"] or later["writingCompleted"])

    def test_study_day_rolls_over_at_four(self):
        with patch("service.activity.datetime") as clock:
            clock.now.return_value = datetime(2026,1,1,3,59,59)
            self.assertEqual(today(), "2025-12-31")
            clock.now.return_value = datetime(2026,1,1,4,0)
            self.assertEqual(today(), "2026-01-01")
