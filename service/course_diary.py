"""Mistakes of the guided lessons. Each one stays until the learner answers it correctly later on."""
from . import coursebook, remember_tasks
from .activity import record

ACTIONS = ("diary", "diary_task", "diary_answer", "diary_rate")
# Lessons keep one row per answer. Runs and positions only grow, so together they give the order.
OPEN = """
    with wrong as (
        select lesson, task, max(run*1000+position) as place, count(*) as times
        from grammar_lesson_attempts where correct=0 group by lesson, task)
    select w.lesson, w.task, w.place, w.times, a.day, a.answer,
        exists(select 1 from grammar_lesson_attempts b where b.lesson=w.lesson and b.task=w.task
               and b.run*1000+b.position > w.place and b.retry=0 and b.correct=1)
        or exists(select 1 from grammar_diary d where d.lesson=w.lesson and d.task=w.task
                  and d.place >= w.place and d.correct=1)
    from wrong w join grammar_lesson_attempts a
        on a.lesson=w.lesson and a.run=w.place/1000 and a.position=w.place%1000
    order by a.day desc, w.lesson, w.place desc
"""


class StaleMistake(Exception):
    """The mistake was corrected on another screen."""


class CourseDiary:
    def __init__(self, db):
        self.db = db

    @staticmethod
    def install(db):
        db.execute("""create table if not exists grammar_diary(
            id integer primary key, lesson text not null, task text not null, place integer not null,
            day text not null, answer text not null, correct integer)""")

    @staticmethod
    def _tasks(key):
        book = coursebook.material(key)
        return {t["id"]: t for t in [*book.tasks, *(t for pair in book.reviews for t in pair)]}

    def _rows(self):
        return [row for row in self.db.execute(OPEN) if row[0] in coursebook.PLAN]

    def count(self):
        return sum(not row[-1] for row in self._rows())

    def _latest(self, key, task):
        """The last wrong answer given in the diary itself is fresher than the one from the lesson."""
        return self.db.execute("""select day, answer from grammar_diary where lesson=? and task=? and correct=0
                                  order by id desc limit 1""", (key, task)).fetchone()

    def summary(self):
        """Topics with the most mistakes come first."""
        rows = self._rows()
        codes = {item["code"]: key for key, item in coursebook.PLAN.items()}
        groups, books = {}, {}
        for key, task_id, place, times, day, answer, fixed in rows:
            if fixed:
                continue
            task = books.setdefault(key, self._tasks(key)).get(task_id)
            if not task:
                continue
            retried = self.db.execute("select count(*) from grammar_diary where lesson=? and task=? and correct=0",
                                      (key, task_id)).fetchone()[0]
            if retried:
                day, answer = max((day, answer), self._latest(key, task_id), key=lambda pair: pair[0])
            # A sentence from an earlier lesson counts for the lesson it repeats.
            topic = codes.get(task.get("origin"), key)
            item = coursebook.PLAN[topic]
            group = groups.setdefault(topic, dict(key=topic, code=item["code"], title=item["title"],
                                                  level=item["level"], items=[]))
            shown = coursebook.material(key).check(task, answer)
            group["items"].append(dict(lesson=key, id=task_id, day=day, times=times + retried, answer=answer,
                                       context=task["context"], prompt=task["prompt"],
                                       example=shown["example"], why=shown["why"], tip=shown.get("tip")))
        found = sorted(groups.values(), key=lambda g: (-sum(i["times"] for i in g["items"]), g["code"]))
        return dict(groups=found, total=sum(len(g["items"]) for g in found), fixed=sum(row[-1] for row in rows))

    def __call__(self, action, key, task_id, text, picked, day):
        if action == "diary":
            return self.summary()
        row = next((r for r in self._rows() if r[0] == key and r[1] == task_id), None)
        task = row and self._tasks(key).get(task_id)
        if not task or row[-1]:
            raise StaleMistake
        if action == "diary_task":
            return dict(task=remember_tasks.public(task))
        remember_tasks.valid(task, text)
        result = coursebook.material(key).check(task, text)
        correct = result["correct"]
        if action == "diary_rate":
            # The learner compares only the wording that the lesson does not recognise.
            if not result.get("uncertain") or type(picked) is not int or picked not in (0, 1):
                raise ValueError("Сначала проверь ответ.")
            correct = bool(picked)
        elif result.get("uncertain"):
            return dict(task=remember_tasks.public(task), result=dict(result, answer=text))
        with self.db:
            self.db.execute("insert into grammar_diary(lesson,task,place,day,answer,correct) values(?,?,?,?,?,?)",
                            (key, task_id, row[2], day, text, int(correct)))
            record(self.db, "grammar", key, correct)
        return dict(task=remember_tasks.public(task), result=dict(result, correct=correct, answer=text, uncertain=False),
                    left=self.count())
