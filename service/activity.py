"""Small daily aggregates, shared by all practice modes in the same profile."""
from datetime import datetime, timedelta


def today():
    # The application and its Anki preset use a 04:00 day boundary.
    return (datetime.now() - timedelta(hours=4)).date().isoformat()


def init(db):
    db.execute("""create table if not exists activity(
        day text not null, area text not null, item text not null,
        attempts integer not null, correct integer not null,
        primary key(day, area, item))""")


def record(db, area, item, correct):
    # The caller commits these counters together with the exercise.
    init(db)
    db.execute("""insert into activity values(?,?,?,1,?)
        on conflict(day,area,item) do update set
        attempts=attempts+1,correct=correct+excluded.correct""",
        (today(), area, item, int(bool(correct))))
