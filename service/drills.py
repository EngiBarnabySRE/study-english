"""Practice is local to the learner's set database. Anki is read-only here."""
import json

from . import voice
from .activity import init, record, today
from .coursebook import forms, matches, moved
from .drill_tasks import BY_MEANING, HARD, MEDIUM, MODES, PICKED, RNG, TRANSLATIONS, Tasks
from .library import ALL, SECTIONS, WORD_LEVEL, normal
from .progress import FIRM
from .word_check import NEAR, RIGHT, WRONG, meaning, sentence, sound, text

SIZES = (5, 10, 20)
BLOCK = 10
LEVEL_ORDER = {name: i for i, name in enumerate(("A1", "A2", "B1", "B2", "C1", "C2"))}
SHELVES = (("topics", "Темы"), ("situations", "Ситуации"), ("levels", "Уровни"),
           ("speech", "Выражения"), ("mine", "Мои"))
SHELF = {"topics": "topics", "situations": "situations", "goals": "situations", "levels": "levels",
         "phrasal": "speech", "phrases": "speech", "mine": "mine", "all": "mine"}


class Drills:
    def __init__(self, library):
        self.library = library
        self.db = library.db
        self.tasks = Tasks(library)
        init(self.db)
        self.db.executescript("""
            create table if not exists drill_session(id integer primary key, state text not null);
            create table if not exists drill_errors(
                mode text, cid integer, primary key(mode,cid));
            create table if not exists drill_words(
                cid integer primary key, step integer not null, day text not null);
        """)

    # Progress ----------------------------------------------------------------

    def _counts(self, day=None):
        rows = self.db.execute("""
            select item,sum(attempts),sum(correct) from activity
            where area='drills' and (? is null or day=?) group by item
        """, (day, day))
        return {key: (attempts, correct) for key, attempts, correct in rows}

    def _errors(self):
        return [(mode, cid) for mode, cid in self.db.execute("select mode,cid from drill_errors")
                if cid in self.library.entries and cid not in self.library.known and mode in MODES]

    def _steps(self):
        """The hardest kind of exercise each word has passed: 1 choice, 2 with support, 3 on its own."""
        return {cid: step for cid, step in self.db.execute("select cid,step from drill_words")
                if cid in self.library.entries}

    def _step(self, cid, level, correct):
        row = self.db.execute("select step from drill_words where cid=?", (cid,)).fetchone()
        step = row[0] if row else 0
        step = max(step, level) if correct else min(step, level - 1)
        self.db.execute("insert or replace into drill_words values(?,?,?)", (cid, step, today()))
        return step

    def daily(self, day=None):
        counts = self._counts(day or today())
        return {"errors": len(self._errors()), "modes": [
            {"name": mode.name, "attempts": counts[key][0], "correct": counts[key][1]}
            for key, mode in MODES.items() if key in counts
        ]}

    def _load(self):
        row = self.db.execute("select state from drill_session where id=1").fetchone()
        state = json.loads(row[0]) if row else None
        # A session saved before an update may hold a card or a mode that is gone.
        if state and any(q["mode"] not in MODES or q["cid"] not in self.library.entries for q in state["questions"]):
            return None
        return state

    # Sections and blocks -------------------------------------------------------

    def _seen(self):
        return [cid for cid in self.library.col.db.list("select id from cards where reps>0 and queue>=0")
                if cid in self.library.entries]

    def _firm(self):
        """Words the learner already recognises well on cards. The next skill is to produce them."""
        return [cid for cid in self.library.col.db.list(
                    "select id from cards where type=2 and queue>=0 and ivl>=?", FIRM)
                if cid in self.library.entries and cid not in self.library.known]

    def _progress(self, cids, steps):
        """Known words count as finished. They are not asked."""
        known = self.library.known
        passed = [HARD if cid in known else steps.get(cid, 0) for cid in cids]
        return {"count": len(passed), "done": sum(step == HARD for step in passed),
                "steps": [passed.count(step) for step in (1, 2, 3)],
                "percent": round(100 * sum(passed) / (HARD * len(passed))) if passed else 0}

    def _blocks(self, source):
        """Ten words each, from simple to rare. The order stays the same between visits."""
        entries = self.library.entries
        cids = sorted(self.library.groups[source][2],
                      key=lambda c: (LEVEL_ORDER.get(WORD_LEVEL.get(normal(entries[c].word)), 9), c))
        blocks = [cids[i:i + BLOCK] for i in range(0, len(cids), BLOCK)]
        if len(blocks) > 1 and len(blocks[-1]) < 4:
            blocks[-2:] = [blocks[-2] + blocks[-1]]
        return blocks

    def _source(self, key):
        if not isinstance(key, str) or key not in self.library.groups or not self.library.groups[key][2]:
            raise ValueError("Набор не найден.")
        return key

    def _block(self, source, number):
        blocks = self._blocks(source)
        if type(number) is not int or not 1 <= number <= len(blocks):
            raise ValueError("Такого блока нет.")
        return blocks[number - 1]

    def _section(self, p):
        source = self._source(p.get("source"))
        name, icon, cids = self.library.groups[source]
        steps, blocks = self._steps(), []
        for number, block in enumerate(self._blocks(source), 1):
            levels = [WORD_LEVEL.get(normal(self.library.entries[c].word)) for c in block]
            levels = [level for level in levels if level]
            blocks.append({"number": number, "words": ", ".join(self.library.entries[c].word for c in block[:4]),
                           "level": max(levels, key=levels.count) if levels else None,
                           **self._progress(block, steps)})
        return {"key": source, "name": name, "icon": icon, **self._progress(cids, steps), "blocks": blocks,
                "next": next((b["number"] for b in blocks if b["done"] < b["count"]), None)}

    def _words(self, p):
        source = self._source(p.get("source"))
        block, steps = self._block(source, p.get("block")), self._steps()
        return {"source": source, "block": p["block"], "name": self.library.groups[source][0],
                **self._progress(block, steps),
                "words": [{**self._card(cid), "step": steps.get(cid, 0), "known": cid in self.library.known}
                          for cid in block]}

    def _card(self, cid):
        entry = self.library.entries[cid]
        return {"id": cid, "word": entry.word, "meaning": meaning(entry), "example": entry.front, "icon": entry.icon,
                "ipa": sound(entry, raw=True), "level": WORD_LEVEL.get(normal(entry.word)),
                "audio": voice.find(entry.word), "exampleAudio": voice.find(entry.front)}

    def _menu(self):
        lib = self.library
        counts, errors, steps, state = self._counts(), self._errors(), self._steps(), self._load()
        day = self._counts(today())
        shelves = {key: [] for key, _ in SHELVES}
        for key, (name, icon, ids) in lib.groups.items():
            shelf = SHELF.get(SECTIONS.get(key, "mine"))
            if shelf and ids:
                shelves[shelf].append({"key": key, "name": name, "icon": icon, **self._progress(ids, steps)})
        firm = self._firm()
        return {
            "active": lib.active, "firm": [len(firm), sum(steps.get(cid) == HARD for cid in firm)],
            "seen": len(self._seen()), "errors": len(errors), "audio": voice.ready(),
            "today": [sum(n for n, _ in day.values()), sum(n for _, n in day.values())],
            "words": [sum(step == n for step in steps.values()) for n in (1, 2, 3)],
            "sections": [{"key": key, "name": name, "items": shelves[key]} for key, name in SHELVES if shelves[key]],
            "modes": [{"key": key, "name": mode.name, "level": mode.level, "note": mode.note,
                       "attempts": counts.get(key, (0, 0))[0], "correct": counts.get(key, (0, 0))[1],
                       "errors": sum(m == key for m, _ in errors)}
                      for key, mode in MODES.items() if self.tasks.available(key)],
            "session": self._view(state) if state else None,
        }

    # Starting ----------------------------------------------------------------

    def _pool(self, p, size):
        """Cards to choose from, the most useful first, with a title for the session."""
        lib = self.library
        source, quick = p.get("source", lib.active), p["action"] == "quick"
        if quick:
            source = "seen"
        if source == "seen":
            pool = self._seen()
            if pool or not quick:
                return pool, "Уже начатые слова"
            source = lib.active
        source = self._source(source)
        label, _, members = lib.groups[source]
        if p.get("block") is not None:
            block = [cid for cid in self._block(source, p["block"]) if cid not in lib.known]
            return block, f"{label} · Блок {p['block']}"
        pool = [cid for cid in lib.col.db.list("select id from cards where queue>=0 order by due,id") if cid in members]
        return (pool[:size * 2] if quick else pool), label

    def _start(self, p):
        size, mode, level = p.get("size", 5), p.get("mode"), p.get("level")
        action = p["action"]
        if type(size) is not int or size not in SIZES:
            raise ValueError("Выбери 5, 10 или 20 заданий.")
        if mode is not None and (not isinstance(mode, str) or mode not in MODES):
            raise ValueError("Выбери режим тренировки.")
        if level is not None and (type(level) is not int or level not in (0, 1, 2, 3)):
            raise ValueError("Выбери сложность.")
        if action == "start" and mode is None and level is None:
            raise ValueError("Выбери режим тренировки.")
        steps, firm = self._steps(), self._firm()
        if action == "recall":
            days = dict(self.db.execute("select cid,day from drill_words"))
            RNG.shuffle(firm)
            # Words that are not written yet come first, then those practised long ago.
            pool = sorted(firm, key=lambda cid: (steps.get(cid) == HARD, days.get(cid, "")))
            items, label = [(None, cid) for cid in pool], "Напиши по памяти"
        elif action == "errors":
            items = [(m, c) for m, c in self._errors() if mode is None or m == mode]
            RNG.shuffle(items)
            pool, label = [cid for _, cid in items], "Повтор ошибок"
        else:
            pool, label = self._pool(p, size)
            RNG.shuffle(pool)
            if mode == "translate":
                pool.sort(key=lambda cid: self.library.entries[cid].front not in TRANSLATIONS
                          and cid not in self.library.dialogs.values())
            elif mode is None:
                pool.sort(key=lambda cid: steps.get(cid, 0))
            items = [(mode, cid) for cid in pool]
        if p.get("block") is not None:
            size = max(size, len(items))
        questions = []
        rotation = Rotation(HARD if action == "recall" else level, self.tasks, BY_MEANING if action == "recall" else MODES)
        ready = set(firm)
        for current, cid in items:
            # One card may have no marked gap or too few parts to rearrange.
            # A word that is recognised well on its card needs no exercises on recognition.
            choices = [current] if current else rotation.modes(max(steps.get(cid, 0), MEDIUM if cid in ready else 0))
            for name in choices:
                question = self.tasks.build(name, cid, pool)
                if question:
                    questions.append(question)
                    rotation.used(name)
                    break
            if len(questions) == size:
                break
        if not questions:
            raise ValueError("Ошибок для повтора нет." if action == "errors" else
                             "Пока нет слов, которые ты уверенно узнаёшь на карточках." if action == "recall" else
                             "Для этого режима пока нет подходящих карточек. Выбери другой набор.")
        repeat = {key: p[key] for key in ("source", "block", "level", "mode", "size") if p.get(key) is not None}
        return {"label": label, "questions": questions, "index": 0, "score": 0, "results": [],
                "repeat": repeat if action == "start" else {"action": "recall", "size": size} if action == "recall" else {}}

    # Showing -----------------------------------------------------------------

    def _view(self, state):
        n = state["index"]
        questions = state["questions"]
        data = {"label": state["label"], "number": n + 1, "total": len(questions),
                "score": state["score"], "done": n == len(questions)}
        if data["done"]:
            steps = self._steps()
            results = {}
            for cid, correct in state.get("results", ()):
                results[cid] = correct and results.get(cid, True)
            data.update(errors=len(self._errors()), repeat=state.get("repeat", {}),
                        words=[{**self._card(cid), "correct": correct, "step": steps.get(cid, 0)}
                               for cid, correct in results.items() if cid in self.library.entries])
            return data
        q = questions[n]
        entry = self.library.entries[q["cid"]]
        mode = q["mode"]
        data.update({key: q[key] for key in ("token", "mode", "prompt", "sentence", "parts", "options", "words",
                                            "meanings", "translation", "correct", "revealed", "note", "answer") if key in q})
        data.update(name=MODES[mode].name, level=MODES[mode].level)
        if mode in ("listen", "spell", "dictation"):
            data["audio"] = voice.find(q["target"] if mode == "dictation" else entry.word)
            del data["prompt"]
        elif mode == "meaning":
            data["audio"] = voice.find(entry.word)
        if "correct" in q or q.get("revealed"):
            data.update(target=q["target"], example=q["example"], word=entry.word, meaning=meaning(entry),
                        card=self._card(q["cid"]), **{k: q[k] for k in ("compare", "missed", "key", "pairs") if k in q})
            if mode == "pairs":
                # «Не помню» leaves the pairs unanswered.
                data.setdefault("pairs", [False] * len(q["key"]))
            if q["example"] in TRANSLATIONS:
                data["exampleRu"] = TRANSLATIONS[q["example"]]
        return data

    # Checking ----------------------------------------------------------------

    def _answer(self, q, p):
        """The verdict and a note for the learner. A near answer leaves the question open once."""
        mode, action, answer = q["mode"], p["action"], p.get("answer")
        if mode == "translate":
            if action != "rate" or not q.get("revealed") or type(p.get("correct")) is not bool:
                raise ValueError("Сначала сравни перевод с примером.")
            return RIGHT if p["correct"] else WRONG, ""
        if action == "skip":
            # Another word with the same meaning was a right thought. Do not call it a mistake.
            return (RIGHT if q.get("twin") else WRONG), ""
        if action != "answer":
            raise ValueError("Нужен ответ на задание.")
        if mode in PICKED:
            if type(answer) is not int or not 0 <= answer < len(q["options"]):
                raise ValueError("Выбери один из вариантов.")
            q["answer"] = q["options"][answer]
            return RIGHT if q["answer"] == q["target"] else WRONG, ""
        if mode == "pairs":
            count = len(q["key"])
            if not isinstance(answer, list) or any(type(i) is not int for i in answer) or sorted(answer) != list(range(count)):
                raise ValueError("Найди пару для каждого слова.")
            q["pairs"] = [given == right for given, right in zip(answer, q["key"])]
            return RIGHT if all(q["pairs"]) else WRONG, ""
        if mode in ("build", "letters"):
            parts = q["parts"]
            if (not isinstance(answer, list) or len(answer) != len(parts)
                    or any(type(i) is not int for i in answer) or sorted(answer) != list(range(len(parts)))):
                raise ValueError("Используй все части по одному разу.")
            built = ("" if mode == "letters" else " ").join(parts[i] for i in answer)
            q["answer"] = built
            if mode == "letters":
                return RIGHT if built.lower() == q["target"].lower() else WRONG, ""
            return RIGHT if any(matches(forms(built), forms(v)) for v in (q["target"], *moved(q["target"]))) else WRONG, ""
        limit = 300 if mode == "dictation" else 180
        if not isinstance(answer, str) or len(answer) > limit or not text(answer):
            raise ValueError("Напиши короткий ответ.")
        q["answer"] = answer.strip()
        check = self.tasks.check
        if mode == "dictation":
            verdict, q["missed"] = sentence(answer, q["target"])
            return verdict, "Почти. Послушай ещё раз: часть слов не совпала." if verdict == NEAR else ""
        if mode == "spell":
            return check.heard(q["cid"], answer, q["target"])
        verdict, note = check.word(q["cid"], answer, q["target"], inflected=mode != "reverse")
        q["twin"] = q.get("twin") or verdict == NEAR and note.startswith("По смыслу")
        return verdict, note

    def _finish(self, state, q, correct):
        q["correct"] = correct
        state["score"] += int(correct)
        mode, level = q["mode"], MODES[q["mode"]].level
        cards = zip(q["cids"], q["pairs"]) if q.get("pairs") else [(cid, correct) for cid in q.get("cids", [q["cid"]])]
        for cid, right in cards:
            self.db.execute("delete from drill_errors where mode=? and cid=?" if right
                            else "insert or ignore into drill_errors values(?,?)", (mode, cid))
            # A synonym instead of the word on the card neither raises nor lowers its step.
            if not (right and q.get("twin")):
                self._step(cid, level, right)
            state.setdefault("results", []).append([cid, bool(right)])
        record(self.db, "drills", mode, bool(correct))
        if state["index"] + 1 == len(state["questions"]):
            self.db.execute("insert or replace into preferences values('drills_finished',?)",
                            (int(today().replace("-", "")),))

    def __call__(self, payload=None):
        if payload is None:
            return self._menu()
        if not isinstance(payload, dict):
            raise ValueError("Не удалось прочитать задание.")
        action = payload.get("action")
        if action == "section":
            return self._section(payload)
        if action == "words":
            return self._words(payload)
        with self.db:
            if action in ("start", "quick", "errors", "recall"):
                if action == "quick" and payload.get("resume") is True:
                    state = self._load()
                    if state:
                        return self._view(state)
                state = self._start(payload)
            else:
                state = self._load()
                if not state:
                    raise ValueError("Начни тренировку заново.")
                q = state["questions"][state["index"]]
                if q["token"] != payload.get("token"):
                    raise ValueError("Задание изменилось. Открой текущую тренировку.")
                if action == "next" and "correct" in q:
                    state["index"] += 1
                    if state["index"] == len(state["questions"]):
                        self.db.execute("delete from drill_session")
                        return self._view(state)
                elif action == "reveal" and q["mode"] == "translate":
                    q["revealed"] = True
                    answer = payload.get("answer")
                    if isinstance(answer, str) and "correct" not in q and text(answer[:400]):
                        q["answer"] = answer[:400].strip()
                        # An exact translation needs no self-assessment.
                        if any(matches(forms(q["answer"]), forms(v)) for v in (q["example"], *moved(q["example"]))):
                            self._finish(state, q, True)
                elif action in ("answer", "rate", "skip"):
                    if "correct" not in q:
                        verdict, note = self._answer(q, payload)
                        q["note"] = note
                        if verdict == NEAR and not q.get("second"):
                            q["second"] = True
                        else:
                            self._finish(state, q, verdict == RIGHT or bool(q.get("twin")))
                else:
                    raise ValueError("Проверь ответ перед переходом дальше.")
            self.db.execute("insert or replace into drill_session values(1,?)", (json.dumps(state),))
            return self._view(state)


class Rotation:
    """Exercises of the right difficulty, the ones used least come first."""

    def __init__(self, level, tasks, modes=MODES):
        self.level = level
        self.usage = {key: 0 for key in modes if tasks.available(key) and key != "translate"}

    def modes(self, step):
        wanted = self.level or min(step + 1, HARD)
        keys = list(self.usage)
        RNG.shuffle(keys)
        # A short or unusual card may fit no exercise of this level. The nearest easier one is next.
        return sorted(keys, key=lambda k: (MODES[k].level > wanted, abs(MODES[k].level - wanted), self.usage[k]))

    def used(self, mode):
        if mode in self.usage:
            self.usage[mode] += 1
