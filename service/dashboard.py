"""Personal learning plan and statistics. No collection snapshots or text in analytics."""
from collections import Counter
from contextlib import closing
from datetime import date, datetime, time, timedelta
import sqlite3

from .activity import init, today


def history(col, db, day, days=35):
    init(db)
    end = date.fromisoformat(day)
    cutoff = col.sched.day_cutoff * 1000
    span = 86400000
    # Use the same boundary as Anki. Undo removes a review directly from this result.
    rows = col.db.all("""
        select cast((?-id-1)/86400000 as integer), count(*),
               sum(case when ease>1 then 1 else 0 end)
        from revlog where ease between 1 and 4 and id<? group by 1
    """, cutoff, cutoff)
    counts = {i: [total, right] for i, total, right in rows}
    extras = {}
    for d, area, attempts, right in db.execute("""
        select day,area,sum(attempts),sum(correct) from activity
        where day<=? group by day,area""", (day,)):
        ago = (end - date.fromisoformat(d)).days
        extras.setdefault(ago, {})[area] = [attempts, right]
    active = set(counts) | set(extras)
    streak = 0
    while streak + (0 if 0 in active else 1) in active:
        streak += 1
    totals = Counter()
    correct = Counter()
    calendar = []
    for ago in reversed(range(days)):
        parts = {"words": counts.get(ago, [0, 0]), **extras.get(ago, {})}
        calendar.append({"day": (end-timedelta(days=ago)).isoformat(),
                         "count": sum(a for a, _ in parts.values())})
        if ago < 7:
            for name, (attempts, right) in parts.items():
                totals[name] += attempts
                correct[name] += right
    three_days = any(i+1 in active and i+2 in active for i in active)
    return {"streak": streak, "threeDays": three_days, "activeDays": len(active), "calendar": calendar,
            "week": dict(totals), "right": dict(correct),
            "daily": {k:v[0] for k,v in extras.get(0, {}).items()}}


def dashboard(profile, goal=None):
    db, col = profile.library.db, profile.col
    day = today()
    if goal is not None:
        if type(goal) is not int or not 1 <= goal <= 5:
            raise ValueError("Цель от 1 до 5 занятий.")
        with db:
            db.execute("insert or replace into preferences values('daily_goal',?)", (goal,))
    row = db.execute("select value from preferences where key='daily_goal'").fetchone()
    state = profile.view()
    stats = history(col, db, day)
    grammar = profile.grammar.daily(day)
    course = profile.grammar.deep.catalog(day)
    drills = profile.drills.daily(day)
    round_done = db.execute("select 1 from preferences where key='drills_finished' and value=?",
                            (int(day.replace("-", "")),)).fetchone()
    written = db.execute("select 1 from grammar_log where day=? and mode in ('write','review') limit 1",
                         (day,)).fetchone()
    dialogues = profile.dialogues.daily(day)
    reading = profile.reading.daily(day)
    seen = state["seen"]
    tomorrow = col.sched.today + 1
    due = dict(col.db.all("""select due,count(*) from cards where queue in (2,3)
        and due between ? and ? group by due""", tomorrow, tomorrow+6))
    week_ago = (col.sched.day_cutoff - 7*86400)*1000
    first = col.db.list("""select min(id) from revlog where ease between 1 and 4 group by cid""")
    gained = sum(ts >= week_ago for ts in first)
    trend = [max(0, seen - sum(t >= (col.sched.day_cutoff-ago*86400)*1000 for t in first))
             for ago in reversed(range(7))]
    badges = [
        ["Первый ответ", seen > 0], ["Три дня подряд", stats["threeDays"]],
        ["50 карточек", seen >= 50], ["Первая тема", grammar["solved"] > 0 or course["solved"] > 0],
        ["Читатель", bool(db.execute("select 1 from activity where area='reading' limit 1").fetchone())],
        ["Собеседник", bool(db.execute("select 1 from activity where area='dialogues' limit 1").fetchone())],
    ]
    with db:
        for i, (_, earned) in enumerate(badges):
            if earned:
                db.execute("insert or ignore into preferences values(?,1)", (f"badge_{i}",))
            else:
                badges[i][1] = bool(db.execute("select 1 from preferences where key=?", (f"badge_{i}",)).fetchone())
    return {"state": state, "day": day, "goal": row[0] if row else 3, **stats,
            "forecast": [due.get(tomorrow+i,0) for i in range(7)], "gained": gained,
            "trend": trend, "badges": badges, "grammar": grammar, "course": course, "drills": drills,
            "dialogues": dialogues, "reading": reading,
            "drillCompleted": bool(round_done), "writingCompleted": bool(written) or profile.grammar.deep.practiced(day)}


def report(profile):
    day = today()
    stats = history(profile.col, profile.library.db, day)
    return format_report(day, stats)


def stored_report(folder):
    """Keep idle subscribers out of the live Anki cache and the backup queue."""
    day = today()
    end = date.fromisoformat(day)
    start = end - timedelta(days=6)
    cutoff = int(datetime.combine(end+timedelta(days=1), time(4)).timestamp())*1000
    week, right, activity_days = Counter(), Counter(), set()
    with closing(sqlite3.connect((folder/"collection.anki2").as_uri()+"?mode=ro", uri=True)) as col:
        for ts, in col.execute("select id from revlog where id>=? and id<? and ease between 1 and 4",
                               (cutoff-7*86400000, cutoff)):
            activity_days.add((end-timedelta(days=(cutoff-ts-1)//86400000)).isoformat())
            week["words"] += 1
    with closing(sqlite3.connect((folder/"sets.sqlite").as_uri()+"?mode=ro", uri=True)) as db:
        if db.execute("select 1 from sqlite_master where type='table' and name='activity'").fetchone():
            for d, area, count, ok in db.execute(
                    "select day,area,attempts,correct from activity where day between ? and ?",
                    (start.isoformat(),day)):
                week[area] += count
                right[area] += ok
                activity_days.add(d)
    calendar = [{"day": d, "count": int(d in activity_days)}
                for d in ((start+timedelta(days=i)).isoformat() for i in range(7))]
    return format_report(day, {"week":dict(week), "right":dict(right), "calendar":calendar})


def format_report(day, stats):
    week = stats["week"]
    right = stats["right"]
    days = sum(d["count"] > 0 for d in stats["calendar"][-7:])
    return (f"Твоя неделя · {stats['calendar'][-7]['day']} — {day}\n\n"
            f"Дней практики — {days} из 7\n"
            f"Ответов по карточкам — {week.get('words',0)}\n"
            f"Тренировка слов — {right.get('drills',0)} из {week.get('drills',0)} верно\n"
            f"Грамматика — {right.get('grammar',0)} из {week.get('grammar',0)} верно\n"
            f"Прочитано текстов — {week.get('reading',0)}\n"
            f"Завершено диалогов — {week.get('dialogues',0)}\n\n"
            "План на сегодня доступен в приложении. Отключить отчёты — /weekly off.")
