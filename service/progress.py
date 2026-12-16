"""Lifetime, per-profile counters. No card text, events, or persistent rollups."""
from collections import defaultdict
from contextlib import ExitStack, closing
from datetime import date, datetime, time, timedelta
import sqlite3

from .activity import today


FIELDS = ("words", "added", "reviews", "recalled", "ms", "grammar", "drills", "reading", "dialogues")
# Manual rescheduling and other administrative events are not answers.
RATED = "type in (0,1,2,3) and ease between 1 and 4 and id<?"
STUDY_DAY = "date(id/1000, 'unixepoch', 'localtime', '-4 hours')"


def _summary(day, rows=None, elapsed=0, db=None):
    days = defaultdict(lambda: dict.fromkeys(FIELDS, 0))
    grades = [0] * 4
    forecast = [0] * 30
    mature = 0
    if rows is not None:
        tomorrow = date.fromisoformat(day) + timedelta(days=1)
        cutoff = int(datetime.combine(tomorrow, time(4)).timestamp()) * 1000
        for stamp, reviews, recalled, ms, *counts in rows(f"""
            select {STUDY_DAY}, sum(type=1), sum(type=1 and ease>1), sum(time),
                   sum(ease=1), sum(ease=2), sum(ease=3), sum(ease=4)
            from revlog where {RATED} group by 1
        """, cutoff):
            days[stamp].update(words=sum(counts), reviews=reviews, recalled=recalled, ms=ms)
            for i, count in enumerate(counts):
                grades[i] += count
        # A first recorded rating may already be a review in an imported history.
        for stamp, n in rows(f"""
            select {STUDY_DAY}, count(*) from
                (select min(id) as id from revlog where {RATED} group by cid)
            group by 1
        """, cutoff):
            days[stamp]["added"] = n
        # Maturity describes the interval, even for buried or suspended cards.
        # Only active, day-based queues have appointments in the forecast.
        mature = rows("select count(*) from cards where reps>0 and type=2 and ivl>=21")[0][0]
        for due, n in rows("""select due,count(*) from cards where queue in (2,3)
                and due between ? and ? group by due""", elapsed + 1, elapsed + 30):
            forecast[due - elapsed - 1] = n

    if db is not None and db.execute(
            "select 1 from sqlite_master where type='table' and name='activity'").fetchone():
        for stamp, area, n in db.execute("""
            select day, area, sum(attempts) from activity
            where day<=? and area in ('grammar','drills','reading','dialogues')
            group by day,area having sum(attempts)>0
        """, (day,)):
            days[stamp][area] = n

    longest = run = 0
    previous = None
    history = []
    for stamp in sorted(days):
        current = date.fromisoformat(stamp)
        run = run + 1 if previous and (current - previous).days == 1 else 1
        longest = max(longest, run)
        previous = current
        history.append(dict(day=stamp, **days[stamp]))
    return dict(day=day, days=history, longest=longest, mature=mature, forecast=forecast, grades=grades)


def progress(profile):
    return _summary(today(), profile.col.db.all, profile.col.sched.today, profile.library.db)


def stored_progress(folder):
    """Do not create a profile, change its queue or evict another learner's undo."""
    day = today()
    with ExitStack() as stack:
        def read(path):
            if path.is_file():
                return stack.enter_context(closing(sqlite3.connect(path.resolve().as_uri() + "?mode=ro", uri=True)))

        col = read(folder / "collection.anki2")
        db = read(folder / "sets.sqlite")
        if col is None:
            return _summary(day, db=db)
        # App collections are created locally at the server's 04:00 boundary.
        created = date.fromtimestamp(col.execute("select crt from col").fetchone()[0])
        elapsed = (date.fromisoformat(day) - created).days
        return _summary(day, lambda sql, *args: col.execute(sql, args).fetchall(), elapsed, db)
