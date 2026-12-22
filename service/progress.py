"""Lifetime, per-profile counters. No card text, events, or persistent rollups."""
from collections import defaultdict
from contextlib import ExitStack, closing
from datetime import date, datetime, time, timedelta
import sqlite3

from .activity import today
from .drill_tasks import BY_MEANING, HARD, MODES


FIELDS = ("words", "added", "reviews", "recalled", "ms", "grammar", "drills", "reading", "dialogues")
FIRM = 7  # A card that returns once a week or less often is recognised well.
# Manual rescheduling and other administrative events are not answers.
RATED = "type in (0,1,2,3) and ease between 1 and 4 and id<?"
STUDY_DAY = "date(id/1000, 'unixepoch', 'localtime', '-4 hours')"


def _has(db, table):
    return db is not None and bool(db.execute(
        "select 1 from sqlite_master where type='table' and name=?", (table,)).fetchone())


def archived_variants(db):
    """Read the profile's card aliases without creating tables in idle or older profiles."""
    if not _has(db, "archived_variants"):
        return {}
    return dict(db.execute("select cid, keep from archived_variants"))


def first_ratings(rows, cutoff, variants):
    # The two databases are separate. Fold one timestamp per card in memory
    # instead of sending unbounded IN lists or rewriting historical revlog rows.
    first = {}
    for cid, stamp in rows(f"select cid, min(id) from revlog where {RATED} group by cid", cutoff):
        keep = variants.get(cid, cid)
        first[keep] = min(first.get(keep, stamp), stamp)
    return first.values()


def card_forecast(rows, elapsed, size, variants):
    forecast = [0] * size
    for cid, due in rows("""select id, due from cards where queue in (2,3)
            and due between ? and ?""", elapsed + 1, elapsed + size):
        if cid not in variants:
            forecast[due - elapsed - 1] += 1
    return forecast


def training(day, firm, db, variants):
    """Word training by kind of exercise and day, and how far the words have got."""
    modes, steps = defaultdict(list), {}
    if _has(db, "activity"):
        for mode, *counts in db.execute("""select item, day, attempts, correct from activity
                where area='drills' and attempts>0 and day<=? order by day""", (day,)):
            modes[mode].append(counts)
    if _has(db, "drill_words"):
        steps = {cid: step for cid, step in db.execute("select cid, step from drill_words") if cid not in variants}
    return dict(modes=[dict(name=mode.name, level=mode.level, memory=key in BY_MEANING, days=modes[key])
                       for key, mode in MODES.items() if key in modes],
                words=[sum(step == n for step in steps.values()) for n in (1, 2, 3)],
                firm=[len(firm), sum(steps.get(cid) == HARD for cid in firm)])


def _summary(day, rows=None, elapsed=0, db=None):
    days = defaultdict(lambda: dict.fromkeys(FIELDS, 0))
    grades = [0] * 4
    forecast = [0] * 30
    mature, firm, variants = 0, [], {}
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
        variants = archived_variants(db)
        # A first recorded rating may already be a review in an imported history.
        for stamp in first_ratings(rows, cutoff, variants):
            study_day = datetime.fromtimestamp(stamp // 1000) - timedelta(hours=4)
            days[study_day.date().isoformat()]["added"] += 1
        # Maturity describes the interval, even for buried or suspended cards.
        # Only active, day-based queues have appointments in the forecast.
        mature = sum(cid not in variants for cid, in rows(
            "select id from cards where reps>0 and type=2 and ivl>=21"))
        forecast = card_forecast(rows, elapsed, 30, variants)
        firm = [cid for cid, in rows("select id from cards where type=2 and queue>=0 and ivl>=?", FIRM)
                if cid not in variants]

    if _has(db, "activity"):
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
    return dict(day=day, days=history, longest=longest, mature=mature, forecast=forecast, grades=grades,
                training=training(day, firm, db, variants))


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
