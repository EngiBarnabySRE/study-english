"""Independent practice with per-lesson resumable sessions in the learner's sets.sqlite."""
import json
from pathlib import Path
import secrets

LESSONS = json.loads(Path(__file__).with_suffix(".json").read_text("utf8"))
BY_KEY = {lesson["key"]: lesson for lesson in LESSONS}
TASKS = {task["id"]: task for lesson in LESSONS for task in lesson["tasks"]}


class StalePractice(Exception):
    pass


class Grammar:
    def __init__(self, db):
        self.db = db
        db.executescript("""
            create table if not exists grammar_answers(
                task text primary key, attempts integer not null, correct integer not null);
            create table if not exists grammar_sessions(
                lesson text primary key, queue text not null, token text not null,
                picked integer, errors integer not null);
        """)

    def summary(self):
        solved = set(row[0] for row in self.db.execute("select task from grammar_answers where correct=1"))
        active = set(row[0] for row in self.db.execute("select lesson from grammar_sessions"))
        return {"lessons": [
            {**{k: v for k, v in lesson.items() if k != "tasks"},
             "total": len(lesson["tasks"]), "active": lesson["key"] in active,
             "solved": sum(t["id"] in solved for t in lesson["tasks"])}
            for lesson in LESSONS]}

    def __call__(self, action="list", key="", token="", picked=None):
        if action == "list":
            return self.summary()
        if key not in BY_KEY:
            raise ValueError("Такой темы нет.")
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
