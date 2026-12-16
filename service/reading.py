"""A shared editorial library. Only selections, answers and bookmarks are personal."""
from datetime import date
from functools import lru_cache
import html
import json
from pathlib import Path
import re

from .activity import today, record
from .library import normal

LEVELS = ("A1", "A2", "B1", "B2")
TOPICS = {"all":"Все темы", "life":"Жизнь", "travel":"Путешествия", "work":"Работа"}
WORD = re.compile(r"[A-Za-z]+(?:['’][A-Za-z]+)*")


@lru_cache(maxsize=1)
def stories():
    library = {}
    for name in list(TOPICS)[1:]:
        data = json.loads(Path(__file__).with_name(f"reading_{name}.json").read_text("utf8"))
        for item in data:
            library[item["key"]] = {**item, "topic": name}
    return library


@lru_cache(maxsize=16)
def scheduled(day, topic):
    groups = [[s for s in stories().values() if s["topic"] == k]
              for k in TOPICS if k != "all" and topic in ("all", k)]
    # Interleave the subjects. Everyone on the same track has the same story today.
    ordered = [g[i] for i in range(max(map(len, groups))) for g in groups if len(g)>i]
    return ordered[date.fromisoformat(day).toordinal() % len(ordered)]


@lru_cache(maxsize=4)
def story_words(level):
    length = LEVELS.index(level)+1
    return {k: frozenset(token.lower().replace("’", "'") for p in story["parts"][:length]
                         for token in WORD.findall(p["en"])) for k,story in stories().items()}


class Reading:
    def __init__(self, profile):
        self.profile, self.lib = profile, profile.library
        self.db = self.lib.db
        self.db.executescript("""
            create table if not exists reader(
                id integer primary key, level text, topic text, saved_set text);
            create table if not exists reading_log(
                day text, story text, level text, answers text, score integer,
                primary key(day,story,level));
        """)
        with self.db:
            self.db.execute("insert or ignore into reader values(1,null,'all',null)")

    def settings(self):
        level, topic, saved = self.db.execute("select level,topic,saved_set from reader where id=1").fetchone()
        inferred = self.lib.active.removeprefix("level_").upper()
        return level or (inferred if inferred in LEVELS else "A1"), topic, saved

    def daily(self, day):
        level, topic, _ = self.settings()
        story = scheduled(day, topic)
        return {"key": story["key"], "title": story["title"], "level": level, "topic": topic}

    def recommend(self, level, current, read, topic):
        col = self.lib.col
        recent = {self.lib.entries[cid].word.lower() for cid in col.db.list(
            "select distinct cid from revlog where id>=? and ease between 1 and 4",
            (col.sched.day_cutoff - 30*86400)*1000) if cid in self.lib.entries}
        if not recent:
            return None
        scores = [(len(words & recent), key not in read, key)
                  for key, words in story_words(level).items() if key != current
                  and (topic == "all" or topic == stories()[key]["topic"])]
        count, _, best = max(scores, default=(0, False, ""))
        if not count:
            return None
        return {"title":stories()[best]["title"], "key":best, "count":count}

    def glossary(self, parts, saved):
        known = self.lib.groups[saved][2] if saved in self.lib.groups else set()
        seen = set(self.lib.col.db.list("select id from cards where reps>0"))
        out = []
        for part in parts:
            words = {}
            for token in WORD.findall(part["en"]):
                word = token.lower().replace("’", "'")
                if word in words:
                    continue
                cid = self.lib.first.get(word)
                entry = self.lib.entries.get(cid)
                meaning = part["words"].get(word) or (entry.short if entry else None)
                if meaning:
                    words[word] = {"meaning":meaning,"focus":word in part["words"],
                                   "saved":cid in known, "seen":cid in seen}
            out.append({"en":part["en"],"ru":part["ru"],"words":words})
        return out

    def save(self, info, payload, saved):
        index, word = payload.get("part"), payload.get("word")
        if type(index) is not int or not 0 <= index < len(info) or not isinstance(word, str):
            raise ValueError("Выбери слово в тексте.")
        part = info[index]
        if word not in part["words"]:
            raise ValueError("Слово не найдено в этом тексте.")
        if saved not in self.lib.groups or not re.fullmatch(r"p[0-9]+", saved):
            existing = {normal(g[0]) for g in self.lib.groups.values()}
            label = "Из чтения"
            i = 1
            while normal(label) in existing:
                i += 1
                label = "Из чтения " + str(i)
            saved = self.lib.edit("create", "", label, None, None)
            with self.db:
                self.db.execute("update reader set saved_set=? where id=1", (saved,))
        cid = self.lib.first.get(word)
        if cid is None:
            # A curated word outside the original deck gets one contextual Basic note.
            col = self.lib.col
            sentence = next(s for s in re.split(r"(?<=[.?!])\s+", part["en"]) if
                            word in [w.lower().replace("’", "'") for w in WORD.findall(s)])
            match = next(m for m in WORD.finditer(sentence) if m[0].lower().replace("’","'")==word)
            model = col.models.get(col.db.scalar("select mid from notes limit 1"))
            note = col.new_note(model)
            note["Front"] = (html.escape(sentence[:match.start()]) + "<b>" + html.escape(match[0]) +
                             "</b>" + html.escape(sentence[match.end():]))
            note["Back"] = "<b>" + html.escape(word) + "</b> — " + html.escape(part["words"][word]["meaning"])
            note.tags = ["engitutor::reading"]
            col.add_note(note, self.lib.home)
            self.lib.refresh()
            cid = self.lib.first[word]
            self.profile._change()
        if cid not in self.lib.groups[saved][2]:
            self.lib.edit("membership", saved, "", cid, True)
            if self.lib.active == saved:
                self.profile._change()
        return saved

    def __call__(self, payload=None):
        payload = payload or {}
        action = payload.get("action", "open")
        day = today()
        level, topic, saved = self.settings()
        if action == "settings":
            level, topic = payload.get("level"), payload.get("topic")
            if level not in LEVELS or not isinstance(topic,str) or topic not in TOPICS:
                raise ValueError("Проверь уровень и тему.")
            with self.db:
                self.db.execute("update reader set level=?,topic=? where id=1", (level,topic))
        elif action not in ("open","save","answer"):
            raise ValueError("Неизвестное действие.")
        current = scheduled(day, topic)
        key = payload.get("key", current["key"]) if action != "settings" else current["key"]
        if not isinstance(key, str) or key not in stories():
            raise ValueError("Текст недоступен.")
        if action in ("save", "answer") and (payload.get("level") != level or "key" not in payload):
            raise ValueError("Открой текст заново. Уровень изменился.")
        article = stories()[key]
        parts = article["parts"][:LEVELS.index(level)+1]
        gloss = self.glossary(parts,saved)
        questions = [article["bonus"], parts[-1]]
        if action == "save":
            saved = self.save(gloss,payload,saved)
            gloss = self.glossary(parts,saved)
        if action == "answer":
            picks = payload.get("answers")
            if (not isinstance(picks,list) or len(picks)!=2 or
                    any(type(x) is not int or x not in range(3) for x in picks)):
                raise ValueError("Выбери ответ на оба вопроса.")
            score = sum(x==q["correct"] for x,q in zip(picks,questions))
            with self.db:
                inserted = self.db.execute("insert or ignore into reading_log values(?,?,?,?,?)",
                                           (day,key,level,json.dumps(picks),score))
                if inserted.rowcount:
                    record(self.db, "reading", key, score==2)
        row = self.db.execute("select answers,score from reading_log where day=? and story=? and level=?",
                              (day,key,level)).fetchone()
        read = set(r[0] for r in self.db.execute("select distinct story from reading_log where level=?", (level,)))
        fields = ("q","options","correct","why") if row else ("q","options")
        return {"key":key, "title":article["title"],"today":current["key"],"topic":topic,"level":level,
                "recommendation":self.recommend(level,key,read,topic),
                "topics":TOPICS, "parts":gloss,"section":article["topic"],
                "savedName":self.lib.groups[saved][0] if saved in self.lib.groups else "Из чтения",
                "questions":[{k:q[k] for k in fields} for q in questions],
                "answers":json.loads(row[0]) if row else None,"score":row[1] if row else None,
                "library":[{"key":k,"title":a["title"],"topic":a["topic"],"read":k in read}
                           for k,a in stories().items()]}
