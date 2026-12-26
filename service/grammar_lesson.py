"""Persistent guided lesson with its own queue, attempts and review dates."""
from datetime import date, timedelta
import json
import secrets

from .activity import record
from . import coursebook, remember_tasks


KEY = coursebook.PILOT
INTERVALS = (1, 3, 7, 14, 30)
KNOWN = 2
ACTIONS = ("lesson", "lesson_answer", "lesson_next", "lesson_review", "lesson_restart")


class StalePractice(Exception):
    pass



class SavedPractice:
    """One saved state per key. Every step changes the token, so an old screen cannot answer twice."""
    def __init__(self, db, key):
        self.db = db
        self.key = key
        self.row = key

    @staticmethod
    def install(db):
        db.executescript("""
            create table if not exists grammar_lesson_session(
                lesson text primary key, token text not null, state text not null);
            create table if not exists grammar_lesson_attempts(
                lesson text, run integer, position integer, task text, skill text, kind text,
                review integer, retry integer, day text, gap integer, answer text, correct integer,
                primary key(lesson, run, position));
            create index if not exists grammar_lesson_day on grammar_lesson_attempts(day);
        """)

    @staticmethod
    def _empty():
        raise NotImplementedError

    def _load(self):
        row = self.db.execute("select token,state from grammar_lesson_session where lesson=?", (self.row,)).fetchone()
        return (row[0], json.loads(row[1])) if row else ("", self._empty())

    def _store(self, previous, state):
        token = secrets.token_hex(8)
        values = token, json.dumps(state, ensure_ascii=False), self.row
        if previous:
            change = self.db.execute("update grammar_lesson_session set token=?,state=? where lesson=? and token=?",
                                     (*values, previous))
        else:
            change = self.db.execute("insert or ignore into grammar_lesson_session(token,state,lesson) values(?,?,?)",
                                     values)
        if change.rowcount != 1:
            raise StalePractice
        return token


class DetailedLesson(SavedPractice):
    def __init__(self, db, key=KEY):
        super().__init__(db, key)

    @property
    def book(self):
        return coursebook.material(self.key)

    @staticmethod
    def _empty():
        return dict(run=0, index=0, queue=[], base=0, review=False, reviews=0, passed=False,
                    result=None, step=0, due=None, last=None, remainingErrors=0, uncertain=0, recent=[])

    def skip(self, day):
        """The learner already knows the topic. The first review comes in a week instead of tomorrow."""
        token, state = self._load()
        if state["run"] or state["passed"]:
            raise StalePractice
        due = date.fromisoformat(day) + timedelta(days=INTERVALS[KNOWN])
        state.update(passed=True, step=KNOWN, last=day, due=due.isoformat())
        self._store(token, state)
        return state["due"]

    @staticmethod
    def _summary(state, day):
        started = state["run"] > 0
        total = len(state["queue"]) if started else coursebook.LESSON
        return dict(started=started, done=started and state["index"] == total, total=total,
                    index=state["index"], review=state["review"], passed=state["passed"],
                    step=state["step"], due=state["due"], ready=bool(state["due"] and state["due"] <= day),
                    remainingErrors=state["remainingErrors"], uncertain=state["uncertain"], recent=state["recent"])

    def summary(self, day):
        return self._summary(self._load()[1], day)

    def catalog(self, day, include_lessons=False):
        """One query for the whole map. The pilot keeps its original key and queue."""
        rows = self.db.execute("""select lesson,state from grammar_lesson_session order by
            (select max(rowid) from grammar_lesson_attempts a where a.lesson=grammar_lesson_session.lesson) desc""")
        summaries = {k:self._summary(json.loads(raw),day) for k,raw in rows if k in coursebook.PLAN}
        due = sorted((s["due"],k) for k,s in summaries.items() if s["ready"])
        active = [k for k,s in summaries.items() if s["started"] and not s["done"]]
        remaining = [k for k in coursebook.PLAN if not summaries.get(k,{}).get("passed")]
        # Respect a learner who starts at A2/B1/B2. Do not make them finish
        # beginner units to continue where they opted in.
        last = next(iter(summaries), None)
        preferred = coursebook.PLAN[last]["level"] if last else "A1"
        same = [k for k in remaining if coursebook.PLAN[k]["level"]==preferred]
        higher = [k for k in remaining if coursebook.PLAN[k]["level"]>preferred]
        next_key = (active or same or higher or remaining or [last])[0]
        key = due[0][1] if due else next_key
        result = dict(total=len(coursebook.PLAN),solved=len(coursebook.PLAN)-len(remaining),
                      due=len(due),active=bool(active),next=key,continueKey=next_key,
                      title=coursebook.PLAN[key]["title"],level=coursebook.PLAN[key]["level"])
        if include_lessons:
            result["lessons"] = [dict(item,progress=summaries.get(k)) for k,item in coursebook.PLAN.items()]
        return result

    def practiced(self, day):
        # A scheduled review has two exercises. Retrying the first one alone
        # does not count as the day's full review.
        return bool(self.db.execute("""
            select 1 from grammar_lesson_attempts where day=? and (
                (review=0 and kind='write') or (review=1 and retry=0 and position=1)
            ) limit 1
        """, (day,)).fetchone())

    def _start(self, state, review):
        tasks = self.book.tasks
        if review:
            # Rotate examples separately from the interval so an error doesn't
            # make tomorrow's review repeat the same pair of sentences.
            tasks = self.book.reviews[state["reviews"] % len(self.book.reviews)]
            state["reviews"] += 1
        state.update(run=state["run"] + 1, queue=[t["id"] for t in tasks], base=len(tasks),
                     index=0, review=review, result=None, remainingErrors=0, uncertain=0)

    def _task(self, state):
        tasks = (self.book.reviews[(state["reviews"] - 1) % len(self.book.reviews)]
                 if state["review"] else self.book.tasks)
        task_id = state["queue"][state["index"]]
        return next(task for task in tasks if task["id"] == task_id)

    def _answer(self, state, text, day):
        if state["result"] is not None:
            raise StalePractice
        task = self._task(state)
        remember_tasks.valid(task, text)
        result = self.book.check(task, text)
        state["result"] = dict(result, answer=text)
        retry = state["index"] >= state["base"]
        if not retry and not result["correct"]:
            state["queue"].append(task["id"])
            state["remainingErrors"] += 1
            state["uncertain"] += int(result.get("uncertain", False))
        elif retry and result["correct"]:
            state["remainingErrors"] -= 1
        # A later correction or a delayed tap on Next must not postpone the review.
        if not retry:
            state["answered"] = day
        gap = None
        if state["review"]:
            gap = (date.fromisoformat(day) - date.fromisoformat(state["last"])).days
        return (self.key, state["run"], state["index"], task["id"], task["skill"], task["kind"],
                int(state["review"]), int(retry), day, gap, text,
                None if result.get("uncertain") else int(result["correct"]))

    @staticmethod
    def _advance(state):
        if state["result"] is None:
            raise StalePractice
        state["index"] += 1
        state["result"] = None
        if state["index"] != len(state["queue"]):
            return
        # Replaying the lesson never cancels or delays an existing review.
        if not state["passed"] or state["review"]:
            last = date.fromisoformat(state["answered"])
            missed = len(state["queue"]) - state["base"]
            step = 0
            if state["review"]:
                total = state["base"]
                gap = (last - date.fromisoformat(state["last"])).days
                entry = dict(day=state["answered"], gap=gap, total=total, right=total - missed)
                state["recent"] = [entry, *state["recent"][:4]]
                if missed == 0:
                    step = state["step"] + 1
                elif missed == state["uncertain"]:
                    # No known errors. Ask again tomorrow without losing a step.
                    step = state["step"]
            due = None
            if step < len(INTERVALS):
                due = (last + timedelta(days=1 if missed else INTERVALS[step])).isoformat()
            state.update(step=step, last=state["answered"], due=due, passed=True)

    def _response(self, state, token, day):
        out = self._summary(state, day)
        stats = {skill: dict(right=right, total=total) for skill, right, total in self.db.execute("""
            select skill,coalesce(sum(correct),0),count(*) from grammar_lesson_attempts
            where lesson=? and run=? and retry=0 group by skill
        """, (self.key, state["run"]))}
        out.update(token=token, stats=stats, errors=len(state["queue"]) - state["base"] - state["uncertain"],
                   retry=not out["done"] and state["index"] >= state["base"])
        if not out["done"]:
            out["task"] = remember_tasks.public(self._task(state))
            if state["result"] is not None:
                out["result"] = dict(state["result"], sheet=coursebook.topic(self.key, self._task(state)))
        else:
            # A learner can revisit the reasons after the retries. Keep this
            # out of the exercise payload, where it would reveal the answers.
            out["recap"] = self._recap(state["run"])
        return out

    def _recap(self, run):
        items = {t["id"]: t for t in self.book.tasks}
        items.update((t["id"], t) for pair in self.book.reviews for t in pair)
        rows = self.db.execute("""
            select task, kind, answer, correct, retry from grammar_lesson_attempts
            where lesson=? and run=? order by position
        """, (self.key, run)).fetchall()
        corrected = {task for task, _, _, ok, retry in rows if retry and ok}
        kinds, notes = {}, []
        for task, kind, answer, ok, retry in rows:
            if retry:
                continue
            score = kinds.setdefault(kind, {"right": 0, "total": 0})
            score["total"] += 1
            score["right"] += int(bool(ok))
            if ok or task not in items:
                continue
            item = items[task]
            response = self.book.check(item, answer)
            notes.append(dict(id=task, context=item["context"], answer=answer,
                              example=response["example"], why=response["why"],
                              uncertain=ok is None, fixed=task in corrected))
        return dict(kinds=kinds, notes=notes)

    def run(self, action, key, token, text, day):
        if key != self.key or action not in ACTIONS:
            raise ValueError("Подробный урок для этой темы недоступен.")
        current, state = self._load()
        info = self._summary(state, day)
        attempt = None
        if action == "lesson":
            if info["started"]:
                return self._response(state, current, day)
            self._start(state, False)
        elif action == "lesson_review":
            if not info["ready"]:
                raise StalePractice
            if info["started"] and not info["done"]:
                return self._response(state, current, day)
            self._start(state, True)
        elif not current or current != token:
            raise StalePractice
        elif action == "lesson_restart":
            if not info["done"]:
                raise StalePractice
            self._start(state, False)
        elif info["done"]:
            raise StalePractice
        elif action == "lesson_answer":
            attempt = self._answer(state, text, day)
        else:
            self._advance(state)
        with self.db:
            current = self._store(current, state)
            if attempt is not None:
                # The phone could have sent its own answer to the same task of this lesson.
                self.db.execute("insert or replace into grammar_lesson_attempts values(?,?,?,?,?,?,?,?,?,?,?,?)", attempt)
                if not state["result"].get("uncertain"):
                    record(self.db, "grammar", self.key, state["result"]["correct"])
            return self._response(state, current, day)
