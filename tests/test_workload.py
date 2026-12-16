"""Exercise the advice against disposable, real Anki collections."""
from pathlib import Path
import tempfile
import unittest

from anki.collection import Collection

from service.workload import recommend


DAY = 86_400_000


class WorkloadTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.col = Collection(str(Path(tmp.name) / "collection.anki2"))
        self.addCleanup(self.col.close)
        self.end = self.col.sched.day_cutoff * 1000

    def log(self, events):
        rows = [(ts, cid, ease, previous, kind) for cid, (ts, kind, ease, previous)
                in enumerate(events, 1)]
        self.col.db.transact(lambda: self.col.db.executemany("""
            insert into revlog(id,cid,usn,ease,ivl,lastIvl,factor,time,type)
            values (?,?,0,?,1,?,0,1000,?)
        """, rows))

    def history(self, days, total=20, failures=0, new=0):
        events = []
        for ago in days:
            start = self.end - (ago + 1) * DAY
            events += [(start + i, 1, 1 if i < failures else 3, 5) for i in range(total)]
            events += [(start + total + i, 0, 4, 0) for i in range(new)]
        self.log(events)

    def add_card(self):
        note = self.col.new_note(self.col.models.current())
        note.fields[0] = f"Card {self.col.card_count()}"
        note.fields[1] = "Example"
        self.col.add_note(note, self.col.decks.selected())
        return self.col.db.scalar("select id from cards where nid=?", note.id)

    def queue(self, *pairs):
        cards = []
        for queue, offset in pairs:
            card = self.col.get_card(self.add_card())
            card.type = 2 if queue != 0 else 0
            card.queue = queue
            card.due = self.col.sched.today + offset
            cards.append(card)
        self.col.update_cards(cards)

    def test_empty_profile_and_pause(self):
        result = recommend(self.col, 7, 90)
        self.assertEqual(set(result), {"suggested", "reason", "accuracy", "reviews", "overdue", "due"})
        self.assertEqual(result["suggested"], 7)
        self.assertEqual(result["reviews"], 0)
        self.assertIsNone(result["accuracy"])
        self.assertTrue(result["reason"])
        self.history(range(1, 12), new=7)
        self.assertEqual(recommend(self.col, 0, 90)["suggested"], 0)
        self.queue(*[(2, -2)] * 12)
        paused = recommend(self.col, 0, 90)
        self.assertEqual(paused["suggested"], 0)
        self.assertEqual(paused["overdue"], 12)
        self.assertEqual(paused["reviews"], 220)

    def test_time_window_and_types(self):
        start = self.end - 14 * DAY
        self.log([(start - 1, 1, 1, 3), (self.end, 1, 4, 3),
                  (start, 1, 1, 2), (start + 1, 1, 2, 4), (start + 2, 1, 3, 2),
                  (self.end - 1, 1, 4, 5), (start + 3, 1, 0, 3), (start + 4, 1, 5, 3)]
                 + [(start + 10 + kind, kind, 1, 0) for kind in (0, 2, 3, 4, 5)])
        actual = recommend(self.col, 10, 90)
        self.assertEqual(actual["reviews"], 4)
        self.assertEqual(actual["accuracy"], 75)  # Hard is recalled, only Again is a miss.
        self.assertEqual(actual["suggested"], 10)

    def test_only_outstanding_reviews_are_due(self):
        self.queue((2, -1), (2, -3), (2, 0), (2, 1), (0, 0), (1, 0),
                   (3, -1), (4, -1), (-1, -2), (-2, -1), (-3, -1))
        result = recommend(self.col, 5, 90)
        self.assertEqual((result["overdue"], result["due"]), (2, 3))
        self.assertEqual(result["suggested"], 5)

    def test_real_answer_and_undo_restore_both_queries(self):
        self.col.sched.set_due_date([self.add_card()], "0")
        before = recommend(self.col, 10, 90)
        self.assertEqual(before["due"], 1)
        self.assertEqual(before["reviews"], 0)
        self.col.sched.answerCard(self.col.sched.getCard(), 3)
        after = recommend(self.col, 10, 90)
        self.assertEqual(after["due"], 0)
        self.assertEqual(after["reviews"], 1)
        self.assertEqual(after["accuracy"], 100)
        self.col.undo()
        self.assertEqual(recommend(self.col, 10, 90), before)

    def test_two_busy_days_or_few_answers_do_not_change_limit(self):
        self.history([1, 9], total=200, new=10)
        self.assertEqual(recommend(self.col, 10, 90)["suggested"], 10)
        self.col.db.execute("delete from revlog")
        self.history(range(1, 8), total=7, failures=7)
        self.assertEqual(recommend(self.col, 10, 90)["suggested"], 10)

    def test_stable_advice_at_different_targets(self):
        self.history(range(1, 11), total=50, failures=8, new=20)
        result = recommend(self.col, 20, 90)
        self.assertEqual(result["accuracy"], 84)
        self.assertEqual(result["suggested"], 10)
        self.assertIn("84%", result["reason"])
        self.assertIn("90%", result["reason"])
        self.assertEqual(recommend(self.col, 10, 90)["suggested"], 10)
        self.assertEqual(recommend(self.col, 20, 85)["suggested"], 20)

    def test_severe_backlog_with_or_without_history(self):
        self.queue(*[(2, -1)] * 24)
        self.assertLess(recommend(self.col, 10, 90)["suggested"], 10)
        self.history(range(1, 11), new=10)
        self.history([11], total=500)
        self.history([0], total=1)
        result = recommend(self.col, 10, 90)
        self.assertEqual(result["suggested"], 2)
        self.assertIn("24", result["reason"])
        self.assertEqual(recommend(self.col, 2, 90)["suggested"], 2)
        self.assertEqual(recommend(self.col, 1, 90)["suggested"], 1)

    def test_increase_requires_repeated_use_without_backlog(self):
        self.history(range(1, 13), failures=1)
        self.assertEqual(recommend(self.col, 5, 90)["suggested"], 5)
        self.col.db.execute("delete from revlog")
        self.history(range(1, 13), failures=1, new=5)
        self.assertEqual(recommend(self.col, 4, 90)["suggested"], 4)
        self.assertEqual(recommend(self.col, 5, 90)["suggested"], 6)
        self.assertEqual(recommend(self.col, 6, 90)["suggested"], 6)
        self.queue((2, -1))
        self.assertEqual(recommend(self.col, 5, 90)["suggested"], 5)

    def test_no_raise_after_recent_drop_or_at_upper_bound(self):
        self.history(range(7, 14), total=100, new=5)
        self.history(range(1, 6), total=20, failures=4, new=5)
        self.assertGreater(recommend(self.col, 5, 90)["accuracy"], 95)
        self.assertEqual(recommend(self.col, 5, 90)["suggested"], 5)
        self.col.db.execute("delete from revlog")
        self.history(range(1, 13), total=100, new=100)
        self.assertEqual(recommend(self.col, 100, 90)["suggested"], 100)

    def test_busy_today_is_not_debt_but_blocks_an_increase(self):
        self.history(range(1, 13), total=10, new=5)
        self.assertEqual(recommend(self.col, 5, 90)["suggested"], 6)
        self.queue(*[(2, 0)] * 11)
        result = recommend(self.col, 5, 90)
        self.assertEqual((result["overdue"], result["due"]), (0, 11))
        self.assertEqual(result["suggested"], 5)
        self.queue(*[(2, -1)] * 5)
        self.assertEqual(recommend(self.col, 5, 90)["suggested"], 2)
