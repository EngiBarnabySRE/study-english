"""A card merge changes word counts, never the learner's answer history."""
from contextlib import closing
from datetime import datetime, timedelta
from pathlib import Path
import sqlite3
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import Mock, patch

from service.dashboard import dashboard
from service.progress import progress, stored_progress


class VariantProgressTest(unittest.TestCase):
    @patch("service.dashboard.today", return_value="2026-01-10")
    @patch("service.progress.today", return_value="2026-01-10")
    def test_earliest_answer_counts_once_and_all_attempts_survive(self, *_):
        folder = Path(self.enterContext(TemporaryDirectory()))
        col = self.enterContext(closing(sqlite3.connect(folder / "collection.anki2")))
        db = self.enterContext(closing(sqlite3.connect(folder / "sets.sqlite")))
        start = datetime(2026, 1, 10, 4)
        col.executescript("""
            create table col(crt integer);
            create table revlog(id integer primary key, cid, type, ease, time);
            create table cards(id integer primary key, reps, type, queue, ivl, due);
            insert into cards values (10,1,2,2,40,101), (11,1,2,-1,27,101), (12,1,2,-1,28,101),
                                     (20,0,0,0,0,1), (21,1,2,-1,30,102),
                                     (30,1,2,-1,24,103), (31,1,2,2,13,108);
        """)
        db.executescript("""
            create table preferences(key text primary key, value integer);
            create table grammar_log(day, mode);
        """)
        col.execute("insert into col values(?)", (int((start - timedelta(days=100)).timestamp()),))
        for index, (ago, cid, kind, ease) in enumerate([
            (8, 12, 0, 1), (2, 11, 1, 2), (1, 21, 0, 3),
            (0, 10, 1, 4), (0, 30, 1, 3), (0, 31, 0, 2)
        ]):
            stamp = int((start - timedelta(days=ago)).timestamp()) * 1000 + index
            col.execute("insert into revlog values(?,?,?,?,500)", (stamp, cid, kind, ease))
        col.commit()
        before = stored_progress(folder)  # Legacy profile without an archive table.
        self.assertEqual([d["added"] for d in before["days"]], [1, 1, 1, 3])
        self.assertEqual(before["mature"], 5)

        with db:
            db.execute("create table archived_variants(cid integer primary key, keep, prior_did, prior_queue)")
            # The first answer to 10 is on its second archived copy. For 20 the
            # entire history is on 21. Card 30 was manually suspended, not archived.
            db.executemany("insert into archived_variants values(?,?,1,2)",
                           [(11, 10), (12, 10), (21, 20)] + [(i, 10) for i in range(100, 1200)])
        col.setlimit(sqlite3.SQLITE_LIMIT_VARIABLE_NUMBER, 8)
        profile = Mock()
        profile.library.db = db
        profile.col.db.all.side_effect = lambda sql, *args: col.execute(sql, args).fetchall()
        profile.col.sched.today = 100
        profile.col.sched.day_cutoff = int((start + timedelta(days=1)).timestamp())
        profile.view.return_value = {"seen": 4}
        profile.grammar.course.return_value = {"solved": 0}
        profile.grammar.former.return_value = set()

        result = progress(profile)
        self.assertEqual(result, stored_progress(folder))
        self.assertEqual([d["added"] for d in result["days"]], [1, 0, 1, 2])
        self.assertEqual(result["mature"], 2)
        self.assertEqual(result["forecast"][:8], [1, 0, 0, 0, 0, 0, 0, 1])
        self.assertEqual(result["grades"], before["grades"])
        self.assertEqual(result["longest"], before["longest"])
        for key in ("words", "reviews", "recalled", "ms"):
            self.assertEqual([d[key] for d in result["days"]], [d[key] for d in before["days"]])

        summary = dashboard(profile)
        self.assertEqual(summary["gained"], 3)
        self.assertEqual(summary["trend"], [1, 1, 1, 1, 1, 2, 4])
        self.assertEqual(summary["forecast"], result["forecast"][:7])
        self.assertEqual(summary["week"]["words"], 5)
        self.assertEqual(summary["streak"], 3)
