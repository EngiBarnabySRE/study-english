"""Full history is read-only, including when the learner has no open profile."""
from datetime import date, datetime, time, timedelta
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from fastapi.testclient import TestClient

from service.activity import init, record, today
from service.cards import Vocabulary
from service.main import Settings, create
from service.progress import stored_progress


def start(day):
    return int(datetime.combine(date.fromisoformat(day), time(4)).timestamp()) * 1000


class ProgressTest(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.app = create(Settings(self.root, "", "", frozenset(), demo=True))
        self.client = self.enterContext(TestClient(self.app))
        self.profiles = self.app.state.profiles

    def get(self):
        response = self.client.get("/api/progress")
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.headers["cache-control"], "no-store")
        return response.json()

    def test_requires_login_and_does_not_create_an_empty_profile(self):
        (self.root / "seed.apkg").touch()
        with TestClient(create(Settings(self.root, "", "", frozenset()))) as client:
            self.assertEqual(client.get("/api/progress").status_code, 401)
        self.assertFalse((self.root / "profiles").exists())
        empty = dict(day=today(), days=[], longest=0, mature=0, forecast=[0] * 30, grades=[0] * 4,
                     training=dict(modes=[], words=[0, 0, 0], firm=[0, 0]))
        self.assertEqual(self.get(), empty)
        self.assertFalse(self.profiles.open)
        self.assertFalse((self.root / "demo").exists())
        self.client.get("/api/today").raise_for_status()
        self.assertEqual(self.get(), empty)

    def test_active_profile_undo_and_isolation(self):
        state = self.client.get("/api/vocabulary").json()
        before = self.get()
        first = self.client.post("/api/vocabulary/answer", json={
            "version": state["version"], "rating": 4}).json()
        result = self.get()
        self.assertEqual(result["grades"], [0, 0, 0, 1])
        self.assertEqual(result["longest"], 1)
        self.assertEqual(result["days"][0]["words"], 1)
        self.assertEqual(result["days"][0]["added"], 1)
        self.assertEqual(result["days"][0]["reviews"], 0)
        self.assertEqual(self.profiles.worker.submit(self.profiles._run, 2, "progress").result(), before)
        self.assertEqual(self.get(), result)
        self.client.post("/api/vocabulary/undo", json={"version": first["version"]}).raise_for_status()
        self.assertEqual(self.get(), before)

    def test_year_leap_day_boundary_grades_and_first_ratings(self):
        jan = start("2024-01-01")
        leap = start("2024-02-29")
        march = start("2024-03-01")
        folder = self.root / "demo" / "1" / "vocabulary"
        with patch("service.progress.today", return_value="2024-03-01"):
            profile = Vocabulary(folder)
            try:
                profile.col.db.executemany("""
                    insert into revlog(id,cid,type,ease,time,usn,ivl,lastIvl,factor)
                    values(?,?,?,?,?,0,5,1,0)
                """, [
                    (jan - 100_000_000, 1, 4, 0, 900), (jan - 1, 1, 0, 1, 100),
                    (jan, 1, 1, 2, 200), (jan + 1, 1, 2, 3, 300),
                    (leap - 1, 2, 1, 1, 400), (leap, 2, 3, 4, 500),
                    (march, 3, 1, 3, 600), (march + 1, 4, 1, 0, 700),
                    (march + 2, 4, 4, 1, 800), (march + 3, 4, 1, 5, 900),
                    (start("2024-03-02"), 5, 1, 4, 1000),
                ])
                with profile.library.db as db:
                    init(db)
                    db.executemany("insert into activity values(?,?,?,?,0)", [
                        ("2024-01-01", "reading", "private", 1),
                        ("2024-01-02", "grammar", "private1", 2),
                        ("2024-01-02", "grammar", "private2", 3),
                        ("2024-01-02", "drills", "x", 4),
                        ("2024-01-03", "dialogues", "y", 1),
                        ("2024-01-04", "drills", "z", 0),
                        ("2024-01-05", "unrelated", "item", 17),
                        ("2024-03-02", "grammar", "future", 10),
                    ])
                changes = db.total_changes
                result = profile.progress()
                self.assertEqual(changes, db.total_changes)
            finally:
                profile.close()
            self.assertEqual(self.get(), result)

        self.assertEqual(result["grades"], [2, 1, 2, 1])
        self.assertEqual(result["longest"], 4)
        self.assertEqual([row["day"] for row in result["days"]], [
            "2023-12-31", "2024-01-01", "2024-01-02", "2024-01-03",
            "2024-02-28", "2024-02-29", "2024-03-01"])
        self.assertEqual(result["days"][1], dict(day="2024-01-01", words=2, added=0, reviews=1,
                         recalled=1, ms=500, grammar=0, reading=1, drills=0, dialogues=0))
        self.assertEqual(result["days"][2]["grammar"], 5)
        self.assertEqual(result["days"][2]["drills"], 4)
        self.assertEqual(result["days"][3]["dialogues"], 1)
        self.assertEqual(result["days"][4]["recalled"], 0)
        self.assertEqual(result["days"][4]["reviews"], 1)
        self.assertEqual(result["days"][5]["reviews"], 0)
        self.assertEqual([row["added"] for row in result["days"]], [1, 0, 0, 0, 1, 0, 1])
        self.assertEqual(sum(row["ms"] for row in result["days"]), 2100)
        self.assertNotIn("private", str(result))

    def test_word_training_open_and_closed(self):
        folder = self.root / "trained"
        yesterday = (date.fromisoformat(today()) - timedelta(days=1)).isoformat()
        profile = Vocabulary(folder)
        try:
            db, col = profile.drills.db, profile.col
            cards = [col.get_card(cid) for cid in col.db.list("select id from cards limit 5")]
            for card, (kind, queue, interval) in zip(cards, [(2, 2, 7), (2, 2, 30), (2, 2, 6), (2, -1, 40), (0, 0, 0)]):
                card.type, card.queue, card.ivl, card.reps = kind, queue, interval, int(kind == 2)
            col.update_cards(cards)
            with db:
                with patch("service.activity.today", return_value=yesterday):
                    record(db, "drills", "reverse", False)
                for mode, correct in (("reverse", True), ("reverse", True), ("choice", True), ("choice", False),
                                      ("removed", True)):
                    record(db, "drills", mode, correct)
                record(db, "grammar", "reverse", True)
                # The recognised word was written. The one that comes back sooner was only chosen.
                db.executemany("insert into drill_words values(?,?,?)",
                               [(cards[0].id, 3, today()), (cards[2].id, 1, today()), (cards[4].id, 2, today())])
            result = profile.progress()["training"]
        finally:
            profile.close()
        self.assertEqual(result, dict(words=[1, 1, 1], firm=[2, 1], modes=[
            dict(name="Выбери слово", level=1, memory=False, days=[[today(), 2, 1]]),
            dict(name="Обратный перевод", level=3, memory=True, days=[[yesterday, 1, 0], [today(), 2, 2]])]))
        self.assertEqual(stored_progress(folder)["training"], result)

    def test_forecast_open_and_closed_mature_and_existing_history(self):
        folder = self.root / "older"
        profile = Vocabulary(folder)
        try:
            # Simulate an earlier install, including a year boundary.
            created = date.fromisoformat(today()) - timedelta(days=410)
            profile.col.crt = start(created.isoformat()) // 1000
        finally:
            profile.close()
        profile = Vocabulary(folder)
        try:
            col = profile.col
            self.assertEqual(col.sched.today, 410)
            cases = [(2, 2, 0, 21), (2, 2, 1, 20), (2, 2, 1, 21), (2, 2, 30, 40),
                     (2, 2, 31, 10), (2, -1, 3, 50), (2, -2, 4, 15),
                     (3, 3, 8, 25), (0, 0, 2, 0), (1, 1, 2, 0)]
            cards = []
            for cid, (kind, queue, due, interval) in zip(col.db.list("select id from cards"), cases):
                card = col.get_card(cid)
                card.type, card.queue, card.due, card.ivl = kind, queue, col.sched.today + due, interval
                # A manually scheduled card with no answer is not part of the started deck.
                card.reps = int(kind != 0 and due != 0)
                cards.append(card)
            col.update_cards(cards)
            result = profile.progress()
            self.assertEqual(result["mature"], 3)
            forecast = [0] * 30
            forecast[0], forecast[7], forecast[-1] = 2, 1, 1
            self.assertEqual(result["forecast"], forecast)
            self.assertEqual(result["days"], [])
        finally:
            profile.close()
        self.assertEqual(stored_progress(folder), result)
