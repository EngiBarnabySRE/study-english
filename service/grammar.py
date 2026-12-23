"""Everything about grammar in each learner's sets.sqlite: lessons, tests, cheat sheets and mistakes."""
from .activity import today
from . import coursebook
from .course_diary import ACTIONS as DIARY, CourseDiary, StaleMistake
from .grammar_lesson import ACTIONS, DetailedLesson, StalePractice
from .grammar_quiz import ACTIONS as QUIZ, Quiz


class Grammar:
    def __init__(self, db):
        self.db = db
        DetailedLesson.install(db)
        self.deep = DetailedLesson(db)
        CourseDiary.install(db)
        self.diary = CourseDiary(db)

    def former(self):
        """Topics of the short lessons that the learner passed before the cheat sheets replaced them."""
        if not self.db.execute("select 1 from sqlite_master where type='table' and name='grammar_log'").fetchone():
            return set()
        return {coursebook.SHORT[name][0] for name, in self.db.execute(
            "select distinct lesson from grammar_log where mode in ('write','review') and correct=1")
            if name in coursebook.SHORT}

    def focus(self, day):
        """Grammar marks of the texts that match what the learner studies now, for the choice of reading."""
        rows = self.deep.catalog(day, True)["lessons"]
        current = {r["key"] for r in rows if r["progress"] and (
            r["progress"]["ready"] or r["progress"]["started"] and not r["progress"]["done"])}
        last = self.db.execute("select lesson from grammar_lesson_attempts order by rowid desc limit 1").fetchone()
        return {name for name, keys in coursebook.SHORT.items() if current.union(last or ()).intersection(keys)}

    def course(self, day):
        """Totals for the daily plan."""
        return dict(self.deep.catalog(day), errors=self.diary.count(), units=len(coursebook.BLOCKS),
                    tests=sum(test["passed"] for test in Quiz.summaries(self.db).values()))

    def index(self, day):
        """The whole map: lessons, unit tests and marks for the cheat sheets."""
        result = self.deep.catalog(day, True)
        former = self.former()
        for lesson in result["lessons"]:
            lesson["short"] = lesson["key"] in former
        return dict(result, tests=Quiz.summaries(self.db))

    def __call__(self, action="course_index", key="", token="", picked=None, text=""):
        day = today()
        if action == "course_index":
            return self.index(day)
        if action in DIARY:
            try:
                return self.diary(action, key, token, text, picked, day)
            except StaleMistake:
                raise StalePractice from None
        if action in QUIZ:
            return Quiz(self.db, key).run(action, token, text, picked, day)
        if key not in coursebook.PLAN:
            raise ValueError("Такой темы нет.")
        if action == "sheet":
            return dict(sheet=coursebook.sheet(key))
        lesson = DetailedLesson(self.db, key)
        if action == "course_guide":
            return dict(guide=coursebook.guide(key), progress=lesson.summary(day))
        if action not in ACTIONS:
            raise ValueError("Неизвестное действие.")
        return lesson.run(action, key, token, text, day)
