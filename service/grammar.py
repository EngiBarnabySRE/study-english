"""Grammar progress, choice exercises and spaced recall in each learner's sets.sqlite."""
from datetime import date, timedelta
import json
from pathlib import Path
import secrets

from .activity import record, today
from . import coursebook
from .course_diary import ACTIONS as DIARY, CourseDiary, StaleMistake
from .grammar_lesson import ACTIONS, INTERVALS, KEY as DEEP_KEY, DetailedLesson, StalePractice

LESSONS = json.loads(Path(__file__).with_suffix(".json").read_text("utf8"))
BY_KEY = {lesson["key"]: lesson for lesson in LESSONS}
TASKS = {task["id"]: task for lesson in LESSONS for task in lesson["tasks"]}
REVIEW = json.loads(Path(__file__).with_name("grammar_review.json").read_text("utf8"))
MODES = ("choice", "write", "review", "retry")


def after(day, days):
    return (date.fromisoformat(day) + timedelta(days=days)).isoformat()


def material(key, task):
    if task in TASKS:
        t = TASKS[task]
        return {"context": t["context"], "why": t["why"], "prompt": t["prompt"],
                "example": t["prompt"].replace("___", t["options"][t["correct"]])}
    return REVIEW[key][int(task.split(":")[1])]


class Grammar:
    def __init__(self, db):
        self.db = db
        DetailedLesson.install(db)
        self.deep = DetailedLesson(db)
        CourseDiary.install(db)
        self.diary = CourseDiary(db)
        db.executescript("""
            create table if not exists grammar_answers(
                task text primary key, attempts integer not null, correct integer not null);
            create table if not exists grammar_sessions(
                lesson text primary key, queue text not null, token text not null,
                picked integer, errors integer not null);
            create table if not exists grammar_schedule(
                lesson text primary key, step integer not null, last_day text not null, due text);
            create table if not exists grammar_recall(
                lesson text not null, mode text not null, task text not null, token text unique,
                answer text, primary key(lesson, mode, task));
            create table if not exists grammar_log(
                id integer primary key, lesson text, task text, mode text, day text,
                answer text, correct integer, gap integer);
            create index if not exists grammar_task_log on grammar_log(task, id);
        """)
        # Earlier builds kept only the latest choice result. Start the clock now,
        # without guessing when those attempts took place.
        day = today()
        with db:
            for lesson in self._progress(day):
                if lesson["solved"] == lesson["total"] and lesson["step"] is None:
                    self._schedule(lesson["key"], day, 0)

    def _schedule(self, key, day, step):
        due = after(day, INTERVALS[step]) if step < len(INTERVALS) else None
        self.db.execute("insert or replace into grammar_schedule values(?,?,?,?)", (key, step, day, due))
        return due

    def _log(self, key, task, mode, answer, correct, day, gap=None):
        self.db.execute("insert into grammar_log(lesson,task,mode,day,answer,correct,gap) values(?,?,?,?,?,?,?)",
                        (key, task, mode, day, answer, int(correct), gap))
        record(self.db, "grammar", key, bool(correct))

    def _progress(self, day, deep=None):
        deep = deep or self.deep.summary(day)
        solved = {r[0] for r in self.db.execute("select task from grammar_answers where correct=1")}
        active = {r[0] for r in self.db.execute("select lesson from grammar_sessions")}
        started = {r[0] for r in self.db.execute("select lesson from grammar_recall where mode='write'")}
        schedule = {k: (i, due) for k, i, due in self.db.execute("select lesson,step,due from grammar_schedule")}
        recall = {r[0] for r in self.db.execute(
            "select distinct lesson from grammar_log where mode in ('write','review') and correct=1")}
        lessons = []
        for lesson in LESSONS:
            key, tasks = lesson["key"], lesson["tasks"]
            step, due = schedule.get(key, (None, None))
            count = sum(t["id"] in solved for t in tasks)
            complete = (count == len(tasks) and key in recall) or (key == DEEP_KEY and deep["passed"])
            lessons.append(dict(key=key, total=len(tasks), solved=count, active=key in active,
                                written=key in recall, writing=key in started, complete=complete,
                                step=step, due=due, ready=bool(due and due <= day)))
        return lessons

    def daily(self, day, deep=None):
        deep = deep or self.deep.summary(day)
        lessons = self._progress(day, deep)
        # Count topics once, keeping the original mode's ready flag and dates
        # separate so Telegram can still open the short lesson on its own.
        due = {l["key"]: l["due"] for l in lessons if l["ready"]}
        if deep["ready"]:
            due[DEEP_KEY] = min(deep["due"], due.get(DEEP_KEY, deep["due"]))
        current = [l["key"] for l in lessons if l["writing"] or l["active"]]
        if deep["started"] and not deep["done"]:
            current.insert(0, DEEP_KEY)
        remaining = [l["key"] for l in lessons if not l["complete"]]
        upcoming = [l["key"] for l in sorted(lessons, key=lambda l: l["due"] or "") if l["due"]]
        pick = min(due, key=due.get) if due else (current or remaining or upcoming or [lessons[0]["key"]])[0]
        errors = self.db.execute("""select count(*) from grammar_log where correct=0 and id in
            (select max(id) from grammar_log group by task)""").fetchone()[0]
        return dict(due=len(due), next=pick, title=BY_KEY[pick]["title"],
                    solved=len(lessons)-len(remaining), total=len(lessons), errors=errors)

    def summary(self):
        day = today()
        deep = self.deep.summary(day)
        lessons = [{**{k: v for k, v in BY_KEY[p["key"]].items() if k != "tasks"}, **p}
                   for p in self._progress(day, deep)]
        stats = {m: dict(attempts=0, correct=0) for m in MODES}
        for mode, count, right in self.db.execute("select mode,count(*),sum(correct) from grammar_log group by mode"):
            stats[mode] = dict(attempts=count, correct=right)
        trends = []
        for key, mode, previous, old_ok, current, now_ok in self.db.execute("""
                select lesson,mode,sum(day<?1),sum(correct*(day<?1)),
                    sum(day>=?1),sum(correct*(day>=?1))
                from grammar_log where day between ?2 and ?3 group by lesson,mode
                order by max(id) desc""", (after(day,-6), after(day,-13), day)):
            if key in BY_KEY:
                trends.append(dict(key=key, mode=mode, previous=previous, oldOk=old_ok,
                                   current=current, nowOk=now_ok))
        diary = []
        for i, key, task, mode, when, answer, fixed in self.db.execute("""
                select id,lesson,task,mode,day,answer,exists(
                    select 1 from grammar_log n where n.task=l.task and n.id>l.id)
                from grammar_log l where id in (select max(id) from grammar_log where correct=0 group by task)
                order by id desc"""):
            if key in BY_KEY and (task in TASKS or task.startswith(key + ":")):
                diary.append(dict(id=str(i), key=key, mode=mode, day=when, answer=answer,
                                  fixed=bool(fixed), **material(key, task)))
        recent = [dict(day=d, key=k, gap=g, correct=bool(c)) for d,k,g,c in self.db.execute(
            "select day,lesson,gap,correct from grammar_log where mode='review' order by id desc limit 10")]
        return dict(lessons=lessons, deep=deep, daily=self.daily(day, deep), stats=stats, diary=diary, trends=trends,
                    recent=recent, intervals=INTERVALS, day=day)

    def _recall(self, action, key, token, picked, text):
        day = today()
        schedule = self.db.execute("select step,last_day,due from grammar_schedule where lesson=?", (key,)).fetchone()
        if action in ("write", "review", "retry"):
            mode = action
            if mode == "retry":
                failed = self.db.execute(
                    "select task from grammar_log where lesson=? and id=? and correct=0", (key, token)).fetchone()
                if not failed:
                    raise StalePractice
                task = failed[0]
            else:
                if mode == "review" and not (schedule and schedule[2] and schedule[2] <= day):
                    raise StalePractice
                index = self.db.execute(
                    "select count(*) from grammar_log where lesson=? and mode in ('write','review')", (key,)
                ).fetchone()[0]
                task = f"{key}:{index % len(REVIEW[key])}"
                # Resuming a saved answer takes precedence over selecting a new example.
                existing = self.db.execute("select task from grammar_recall where lesson=? and mode=?",
                                           (key, mode)).fetchone()
                if existing:
                    task = existing[0]
            self.db.execute("insert or ignore into grammar_recall values(?,?,?,?,null)",
                            (key, mode, task, secrets.token_hex(8)))
            token, answer = self.db.execute(
                "select token,answer from grammar_recall where lesson=? and mode=? and task=?",
                (key, mode, task)).fetchone()
        else:
            row = self.db.execute("select mode,task,answer from grammar_recall where lesson=? and token=?",
                                  (key, token)).fetchone()
            if not row:
                raise StalePractice
            mode, task, answer = row
            if action == "reveal":
                if answer is not None:
                    raise StalePractice
                if not isinstance(text, str) or len(text) > 400:
                    raise ValueError("Ответ должен быть не длиннее 400 символов.")
                answer, token = text.strip(), secrets.token_hex(8)
                self.db.execute("update grammar_recall set answer=?, token=? where lesson=? and mode=? and task=?",
                                (answer, token, key, mode, task))
            else:
                if answer is None:
                    raise StalePractice
                if type(picked) is not int or picked not in (0, 1):
                    raise ValueError("Оцени свой ответ.")
                gap = None
                due = schedule[2] if schedule else None
                if mode == "review":
                    if not due or due > day:
                        raise StalePractice
                    gap = (date.fromisoformat(day) - date.fromisoformat(schedule[1])).days
                    due = self._schedule(key, day, schedule[0]+1 if picked else 0)
                elif mode == "write" and (not schedule or (not picked and (not due or due > day))):
                    due = self._schedule(key, day, 0)
                self._log(key, task, mode, answer, picked, day, gap)
                self.db.execute("delete from grammar_recall where token=?", (token,))
                return dict(done=True, key=key, mode=mode, due=due, gap=gap, success=bool(picked))
        item = material(key, task)
        state = dict(key=key, token=token, mode=mode, done=False,
                     context=item["context"], prompt=item.get("prompt"), revealed=answer is not None)
        if answer is not None:
            state.update(answer=answer, example=item["example"], why=item["why"])
        return state

    def __call__(self, action="list", key="", token="", picked=None, text=""):
        if action == "list":
            return self.summary()
        if action == "course_index":
            return self.deep.catalog(today(), True)
        if action in DIARY:
            try:
                return self.diary(action, key, token, text, picked, today())
            except StaleMistake:
                raise StalePractice from None
        if key in coursebook.PLAN and (action in ACTIONS or action == "course_guide"):
            lesson = DetailedLesson(self.db,key)
            if action == "course_guide":
                return dict(guide=coursebook.guide(key),progress=lesson.summary(today()))
            return lesson.run(action,key,token,text,today())
        if key not in BY_KEY:
            raise ValueError("Такой темы нет.")
        if action in ACTIONS or action == "course_guide":
            raise ValueError("Подробный урок для этой темы недоступен.")
        if action in ("write", "review", "retry", "reveal", "rate"):
            with self.db:
                return self._recall(action, key, token, picked, text)
        lesson = BY_KEY[key]
        tasks = [t["id"] for t in lesson["tasks"]]
        with self.db:
            row = self.db.execute(
                "select queue,token,picked,errors from grammar_sessions where lesson=?", (key,)
            ).fetchone()
            queue, previous, choice, errors = (json.loads(row[0]), *row[1:]) if row else ([], "", None, 0)
            if not queue or any(t not in tasks for t in queue):
                if action != "start":
                    raise StalePractice
                queue, choice, errors = tasks.copy(), None, 0
            elif action != "start" and token != previous:
                raise StalePractice
            elif action == "answer":
                if choice is not None:
                    raise StalePractice
                if type(picked) is not int or not 0 <= picked < len(TASKS[queue[0]]["options"]):
                    raise ValueError("Выбери один из ответов.")
                choice = picked
                correct = int(picked == TASKS[queue[0]]["correct"])
                self.db.execute("""
                    insert into grammar_answers values(?,1,?)
                    on conflict(task) do update set attempts=attempts+1, correct=excluded.correct
                """, (queue[0], correct))
                item = TASKS[queue[0]]
                self._log(key, queue[0], "choice", item["options"][choice], correct, today())
                errors += 1 - correct
            elif action == "next":
                if choice is None:
                    raise StalePractice
                last = queue.pop(0)
                if choice != TASKS[last]["correct"]:
                    queue.append(last)
                choice = None
            elif action != "start":
                raise ValueError("Неизвестное действие.")
            if not queue:
                if not self.db.execute("select 1 from grammar_schedule where lesson=?", (key,)).fetchone():
                    self._schedule(key, today(), 0)
                self.db.execute("delete from grammar_sessions where lesson=?", (key,))
                return {"done": True, "key": key, "total": len(tasks), "errors": errors}
            current = TASKS[queue[0]]
            version = previous if action == "start" and row and queue == json.loads(row[0]) else secrets.token_hex(8)
            self.db.execute("insert or replace into grammar_sessions values(?,?,?,?,?)",
                            (key, json.dumps(queue), version, choice, errors))
            result = {k: current[k] for k in ("context", "prompt", "options")}
            result.update(key=key, token=version, picked=choice, total=len(tasks),
                          left=len(queue), done=False, errors=errors)
            if choice is not None:
                result.update(correct=current["correct"], why=current["why"])
            return result
