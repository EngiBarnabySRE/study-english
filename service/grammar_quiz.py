"""Rounds without a second try: the test of a unit and the quick check of a topic the learner already knows.

Answers are kept with those of the lessons under run 0, so the diary sees the mistakes.
"""
from random import Random

from . import coursebook, remember_tasks
from .activity import record
from .grammar_lesson import DetailedLesson, SavedPractice, StalePractice

ACTIONS = ("quiz", "quiz_again", "quiz_answer", "quiz_rate", "quiz_next")
CHECK = 5
UNKNOWN = "Такого ответа нет в нашем списке. Сравни его с примером и отметь, всё ли в нём верно."


def enough(right, total):
    return right * 5 >= total * 4


def unit_round(block, number):
    """Forms to choose first, translations next. Lessons are mixed, so their order gives nothing away."""
    rng = Random(f"{block}:{number}")
    queue = []
    for i in range(2):
        part = [[key, coursebook.material(key).tests[i]["id"]] for key in coursebook.BLOCKS[block]]
        rng.shuffle(part)
        if queue and part[0][0] == queue[-1][0]:
            part.append(part.pop(0))
        queue += part
    return queue


def check_round(key, number):
    """Every second translation of the lesson. Another try gets the other half."""
    tasks = [t["id"] for t in coursebook.material(key).tasks if t["kind"] == "write" and t["stage"] != "recall"]
    return [[key, task] for task in tasks[number % 2::2][:CHECK]]


class Quiz(SavedPractice):
    def __init__(self, db, key):
        if key not in coursebook.BLOCKS and key not in coursebook.PLAN:
            raise ValueError("Такого теста нет.")
        super().__init__(db, key)
        self.row = "quiz:" + key
        self.unit = key in coursebook.BLOCKS

    @staticmethod
    def _empty():
        return dict(rounds=0, queue=[], answers=[], result=None, best=None, due=None)

    @staticmethod
    def summaries(db):
        """The state of every unit test for the map of the course."""
        found = {}
        for key in coursebook.BLOCKS:
            _, state = Quiz(db, key)._load()
            if state["rounds"]:
                index, total = len(state["answers"]), len(state["queue"])
                found[key] = dict(index=index, total=total, active=index < total, best=state["best"],
                                  passed=state["best"] is not None and enough(state["best"], total))
        return found

    def _start(self, state):
        if not self.unit:
            lesson = DetailedLesson(self.db, self.key)._load()[1]
            if lesson["run"] or lesson["passed"]:
                raise StalePractice
        make = unit_round if self.unit else check_round
        state.update(queue=make(self.key, state["rounds"]), rounds=state["rounds"] + 1, answers=[], result=None)

    @staticmethod
    def _find(key, task_id):
        book = coursebook.material(key)
        return book, next(t for t in book.tasks + book.tests if t["id"] == task_id)

    def _save(self, state, correct, day):
        """Count the answer once it is certain, by the check or by the learner."""
        key, task_id = state["queue"][len(state["answers"])]
        task = self._find(key, task_id)[1]
        state["result"].update(correct=correct, uncertain=False)
        place, = self.db.execute("select coalesce(max(position)+1,0) from grammar_lesson_attempts where lesson=? and run=0",
                                 (key,)).fetchone()
        self.db.execute("insert into grammar_lesson_attempts values(?,0,?,?,?,?,0,0,?,null,?,?)",
                        (key, place, task_id, task["skill"], task["kind"], day, state["result"]["answer"], int(correct)))
        record(self.db, "grammar", key, correct)

    def _finish(self, state, day):
        right = sum(ok for _, ok in state["answers"])
        state["best"] = max(right, state["best"] or 0)
        if not self.unit and enough(right, len(state["queue"])):
            try:
                state["due"] = DetailedLesson(self.db, self.key).skip(day)
            except StalePractice:
                pass  # The lesson was opened on another screen and now has its own progress.

    def _topics(self, state):
        """Results by lesson in the order of the unit, with the reasons for every mistake."""
        found = {}
        for (key, task_id), (answer, ok) in zip(state["queue"], state["answers"]):
            book, task = self._find(key, task_id)
            item = coursebook.PLAN[key]
            topic = found.setdefault(key, dict({k: item[k] for k in ("key", "code", "title")}, right=0, total=0, notes=[]))
            topic["total"] += 1
            topic["right"] += int(ok)
            if not ok:
                shown = book.check(task, answer)
                topic["notes"].append(dict(id=task_id, context=task["context"], answer=answer, example=shown["example"],
                                           why=shown.get("tip") or shown["why"]))
        return sorted(found.values(), key=lambda t: t["code"])

    def _response(self, state, token):
        index, total = len(state["answers"]), len(state["queue"])
        right = sum(ok for _, ok in state["answers"])
        out = dict(token=token, index=index, total=total, right=right, done=index == total, best=state["best"])
        if out["done"]:
            out.update(passed=enough(right, total), due=state["due"], topics=self._topics(state))
            return out
        key, task_id = state["queue"][index]
        out["task"] = remember_tasks.public(self._find(key, task_id)[1])
        if state["result"]:
            out["result"] = dict(state["result"], sheet=key)
        return out

    def run(self, action, token, text, picked, day):
        current, state = self._load()
        index, total = len(state["answers"]), len(state["queue"])
        finished = index == total
        result = state["result"]
        with self.db:
            if action == "quiz":
                if state["rounds"]:
                    return self._response(state, current)
                self._start(state)
            elif not current or current != token:
                raise StalePractice
            elif action == "quiz_again":
                if not finished:
                    raise StalePractice
                self._start(state)
            elif finished:
                raise StalePractice
            elif action == "quiz_answer":
                if result:
                    raise StalePractice
                book, task = self._find(*state["queue"][index])
                remember_tasks.valid(task, text)
                result = state["result"] = dict(book.check(task, text), answer=text)
                if result.get("uncertain"):
                    # The nearest good sentence stays, if there is one.
                    why = result["why"]
                    result["why"] = why.replace(coursebook.UNCERTAIN, UNKNOWN) if coursebook.UNCERTAIN in why else UNKNOWN
                else:
                    self._save(state, result["correct"], day)
            elif action == "quiz_rate":
                # Only a wording that the check does not recognise is left to the learner.
                if not result or not result.get("uncertain"):
                    raise StalePractice
                if type(picked) is not int or picked not in (0, 1):
                    raise ValueError("Оцени свой ответ.")
                result["why"] = result.pop("tip", None) or result["why"]
                self._save(state, bool(picked), day)
            else:
                if not result or result.get("uncertain"):
                    raise StalePractice
                state["answers"].append([result["answer"], result["correct"]])
                state["result"] = None
                if len(state["answers"]) == total:
                    self._finish(state, day)
            return self._response(state, self._store(current, state))
