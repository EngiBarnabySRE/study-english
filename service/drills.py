"""Practice is local to the learner's set database. Anki is read-only here."""
import json
from pathlib import Path
import re
import secrets

from .activity import init, record, today
from .library import VERBS, normal, plain


MODES = {
    "reverse": "Обратный перевод",
    "gap": "Пропуск в предложении",
    "build": "Собери предложение",
    "choice": "Выбери слово",
    "translate": "Самостоятельный перевод",
}
TRANSLATIONS = json.loads(Path(__file__).with_name("translations.json").read_text("utf8"))
TRANSLATIONS.update({plain(item["front"]): item["example_ru"] for item in VERBS})
RNG = secrets.SystemRandom()


def clean_answer(s):
    return normal(s.replace("’", "'").replace("‘", "'")).strip(" .?!…")


def hint(entry):
    # Old card headers sometimes contain the actual inflected form in English.
    text = re.sub(r"\([^()]*[A-Za-z][^()]*\)", "", entry.short)
    text = re.split(r"[A-Za-z]", text)[0].strip(" —:;,(/")
    return text if re.search("[а-яА-ЯёЁ]", text) else ""


def shuffle_parts(front):
    words = front.split()
    if len(words) < 3 or len(words) > 36:
        return []
    width = (len(words) + 6) // 7
    parts = [" ".join(words[i:i+width]) for i in range(0, len(words), width)]
    RNG.shuffle(parts)
    if " ".join(parts) == front:
        parts.append(parts.pop(0))
    return parts if " ".join(parts) != front else []


class Drills:
    def __init__(self, library):
        self.library = library
        self.db = library.db
        init(self.db)
        self.db.executescript("""
            create table if not exists drill_session(id integer primary key, state text not null);
            create table if not exists drill_errors(
                mode text, cid integer, primary key(mode,cid));
        """)

    def _counts(self, day=None):
        rows = self.db.execute("""
            select item,sum(attempts),sum(correct) from activity
            where area='drills' and (? is null or day=?) group by item
        """, (day, day))
        return {key: (attempts, correct) for key, attempts, correct in rows}

    def _errors(self):
        return [(mode, cid) for mode, cid in self.db.execute("select mode,cid from drill_errors")
                if cid in self.library.entries and cid not in self.library.known and mode in MODES]

    def daily(self, day=None):
        counts = self._counts(day or today())
        return {"errors": len(self._errors()), "modes": [
            {"name": name, "attempts": counts[key][0], "correct": counts[key][1]}
            for key, name in MODES.items() if key in counts
        ]}

    def _load(self):
        row = self.db.execute("select state from drill_session where id=1").fetchone()
        return json.loads(row[0]) if row else None

    def _menu(self):
        lib = self.library
        counts = self._counts()
        errors = self._errors()
        state = self._load()
        seen = len(lib.col.db.list("select id from cards where reps>0 and queue>=0"))
        return {
            "active": lib.active, "seen": seen, "errors": len(errors),
            "sources": [{"key": key, "name": name, "count": len(ids)}
                        for key, (name, _, ids) in lib.groups.items() if ids],
            "modes": [{"key": key, "name": name,
                       "attempts": counts.get(key, (0, 0))[0], "correct": counts.get(key, (0, 0))[1],
                       "errors": sum(m == key for m, _ in errors)} for key, name in MODES.items()],
            "session": self._view(state) if state else None,
        }

    def _gap(self, cid, entry):
        fields = self.library.col.db.scalar(
            "select n.flds from notes n join cards c on c.nid=n.id where c.id=?", cid)
        raw = fields.split("\x1f", 1)[0]
        matched = re.search(r"<(?:b|strong)>(.*?)</(?:b|strong)>", raw, re.I | re.S)
        if not matched:
            return None
        answer = plain(matched[1])
        front = plain(raw[:matched.start()] + "___" + raw[matched.end():])
        for word in (entry.word, answer):
            if not clean_answer(word) or re.search(r"(?<!\w)" + re.escape(word) + r"(?!\w)", front, re.I):
                return None
        return {"sentence": front, "target": answer}

    def _options(self, entry, pool):
        options = [entry.word]
        keys = {clean_answer(entry.word)}
        # Keep distractors in the selected material when possible.
        for group in (pool, list(self.library.entries)):
            for cid in RNG.sample(group, min(len(group), 64)):
                candidate = self.library.entries[cid]
                word = clean_answer(candidate.word)
                if word and word not in keys and hint(candidate) and hint(candidate) != hint(entry):
                    options.append(candidate.word)
                    keys.add(word)
                if len(options) == 4:
                    break
            if len(options) == 4:
                break
        RNG.shuffle(options)
        return options if len(options) > 1 else []

    def _question(self, mode, cid, pool):
        entry = self.library.entries[cid]
        clue = hint(entry)
        if not clue or not re.search("[a-zA-Z]", entry.word):
            return None
        q = {"mode": mode, "cid": cid, "token": secrets.token_urlsafe(16),
             "prompt": clue, "target": entry.word, "example": entry.front}
        if mode == "gap":
            gap = self._gap(cid, entry)
            if not gap:
                return None
            q.update(gap)
        if mode == "build":
            target = entry.word if cid in self.library.dialogs.values() else entry.front
            q["parts"] = shuffle_parts(target)
            if not q["parts"]:
                return None
            q["target"] = target
        if mode == "choice":
            q["options"] = self._options(entry, pool)
            if not q["options"]:
                return None
        if mode == "translate":
            if entry.front in TRANSLATIONS:
                q["prompt"] = TRANSLATIONS[entry.front]
                q["translation"] = True
            elif cid in self.library.dialogs.values():
                q["translation"] = True
                q["example"] = entry.word
            else:
                q["translation"] = False
        return q

    def _start(self, p):
        lib = self.library
        size = p.get("size", 5)
        mode = p.get("mode")
        action = p["action"]
        if type(size) is not int or size not in (5, 10):
            raise ValueError("Выбери 5 или 10 заданий.")
        if action == "start" or mode is not None:
            if not isinstance(mode, str) or mode not in MODES:
                raise ValueError("Выбери режим тренировки.")
        entries = lib.entries
        pool = list(entries)
        if action == "errors":
            items = [(m, c) for m, c in self._errors() if mode is None or m == mode]
            RNG.shuffle(items)
            label = "Повтор ошибок"
        else:
            source = p.get("source", lib.active)
            if action == "quick":
                source = "seen"
            if source == "seen":
                pool = lib.col.db.list("select id from cards where reps>0 and queue>=0")
                label = "Уже начатые слова"
                if not pool and action == "quick":
                    source = lib.active
            if source != "seen":
                if not isinstance(source, str) or source not in lib.groups:
                    raise ValueError("Набор не найден.")
                label, _, members = lib.groups[source]
                pool = [cid for cid in lib.col.db.list("select id from cards where queue>=0 order by due,id")
                        if cid in members]
                if action == "quick":
                    pool = pool[:size * 2]
            RNG.shuffle(pool)
            if mode == "translate":
                pool.sort(key=lambda cid: entries[cid].front not in TRANSLATIONS
                          and cid not in lib.dialogs.values())
            if action == "quick":
                mixed = list(MODES)
                RNG.shuffle(mixed)
                items = [(mixed[i % len(mixed)], cid) for i, cid in enumerate(pool)]
            else:
                items = [(mode, cid) for cid in pool]
        questions = []
        for current, cid in items:
            q = self._question(current, cid, pool)
            # A one-card set may have no marked gap or too few parts to rearrange.
            if q is None and action == "quick" and current != "reverse":
                q = self._question("reverse", cid, pool)
            if q is not None:
                questions.append(q)
            if len(questions) == size:
                break
        if not questions:
            raise ValueError("Ошибок для повтора нет." if action == "errors"
                             else "Для этого режима пока нет подходящих карточек. Выбери другой набор.")
        return {"label": label, "questions": questions, "index": 0, "score": 0}

    def _view(self, state):
        n = state["index"]
        questions = state["questions"]
        data = {"label": state["label"], "number": n + 1, "total": len(questions),
                "score": state["score"], "done": n == len(questions)}
        if data["done"]:
            data["errors"] = len(self._errors())
            return data
        q = questions[n]
        entry = self.library.entries[q["cid"]]
        data.update({key: q[key] for key in ("token", "mode", "prompt", "sentence", "parts",
                                            "options", "translation", "correct", "revealed") if key in q})
        if "correct" in q or q.get("revealed"):
            data.update(target=q["target"], example=q["example"], word=entry.word, meaning=hint(entry))
        return data

    def _answer(self, q, p):
        mode = q["mode"]
        if mode == "translate":
            if p["action"] != "rate" or not q.get("revealed") or type(p.get("correct")) is not bool:
                raise ValueError("Сначала сравни перевод с примером.")
            return p["correct"]
        if p["action"] == "skip":
            return False
        if p["action"] != "answer":
            raise ValueError("Нужен ответ на задание.")
        answer = p.get("answer")
        if mode == "choice":
            if type(answer) is not int or not 0 <= answer < len(q["options"]):
                raise ValueError("Выбери один из вариантов.")
            return q["options"][answer] == q["target"]
        if mode == "build":
            parts = q["parts"]
            if (not isinstance(answer, list) or len(answer) != len(parts)
                    or any(type(i) is not int for i in answer) or sorted(answer) != list(range(len(parts)))):
                raise ValueError("Используй все части по одному разу.")
            return " ".join(parts[i] for i in answer) == q["target"]
        if not isinstance(answer, str) or len(answer) > 180 or not clean_answer(answer):
            raise ValueError("Напиши короткий ответ.")
        return clean_answer(answer) == clean_answer(q["target"])

    def __call__(self, payload=None):
        if payload is None:
            return self._menu()
        if not isinstance(payload, dict):
            raise ValueError("Не удалось прочитать задание.")
        action = payload.get("action")
        with self.db:
            if action in ("start", "quick", "errors"):
                if action=="quick" and payload.get("resume") is True:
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
                elif action in ("answer", "rate", "skip"):
                    if "correct" not in q:
                        correct = self._answer(q, payload)
                        q["correct"] = correct
                        state["score"] += int(correct)
                        args = (q["mode"], q["cid"])
                        self.db.execute("delete from drill_errors where mode=? and cid=?" if correct
                                        else "insert or ignore into drill_errors values(?,?)", args)
                        record(self.db, "drills", q["mode"], bool(correct))
                        if state["index"] + 1 == len(state["questions"]):
                            self.db.execute("insert or replace into preferences values('drills_finished',?)",
                                            (int(today().replace("-", "")),))
                else:
                    raise ValueError("Проверь ответ перед переходом дальше.")
            self.db.execute("insert or replace into drill_session values(1,?)", (json.dumps(state),))
            return self._view(state)
