"""Reading access, private bookmarks and exercises. Content lives in catalog.py."""
from datetime import date
import html
import json
import re

from .activity import today, record
from .authored import spot, texts
from .forms import IRREGULAR, bases
from .library import normal
from .reader_pool import SUBJECTS, GENRES, index, practice
from .selection import Selection
from .catalog import (TOPICS, LEVELS, WORD, stories, scheduled, story_words, sections,
                      get_article, editions, features)

SENTENCE = re.compile(r"(?<=[.?!…”])\s+(?=[A-Z“\"‘0-9])|\n")


class Reading:
    def __init__(self, profile):
        self.profile, self.lib = profile, profile.library
        self.db = self.lib.db
        self.db.executescript("""
            create table if not exists reader(
                id integer primary key, level text, topic text, saved_set text);
            create table if not exists reading_mode(id integer primary key,kind text,book text);
            create table if not exists reader_position(book text primary key,number integer);
            create table if not exists reading_bookmarks(story text primary key,paragraph integer);
            create table if not exists reading_notes(story text primary key,note text);
            create table if not exists reading_log(
                day text, story text, level text, answers text, score integer,
                primary key(day,story,level));
        """)
        with self.db:
            self.db.execute("insert or ignore into reader values(1,null,'all',null)")
        self.selection=Selection(self)

    def settings(self):
        level, topic, saved = self.db.execute("select level,topic,saved_set from reader where id=1").fetchone()
        inferred = self.lib.active.removeprefix("level_").upper()
        return level or (inferred if inferred in LEVELS else "A1"), topic, saved

    def daily(self, day):
        level, topic, _ = self.settings()
        story = self.current(day,level,topic)
        return {"key":story["key"], "title":story["title"], "level":story.get("level",level), "topic":topic}

    def mode(self):
        return self.db.execute("select kind,book from reading_mode where id=1").fetchone() or ("auto","")

    def position(self, book):
        row = self.db.execute("select number from reader_position where book=?", (book,)).fetchone()
        return min(len(editions()[book]["pages"]),row[0] if row else 1)

    def fresh(self, day, level, topic, items):
        """Texts of this level that were not read before today. They stay in order all day long."""
        seen = dict(self.db.execute("select story,max(day) from reading_log where level=? group by story", (level,)))
        return [x for x in items if x["level"]==level and (topic=="all" or x["topic"]==topic)
                and seen.get(x["key"],day)==day]

    def current(self, day, level, topic):
        kind, book = self.mode()
        number = date.fromisoformat(day).toordinal()
        if kind=="personal":
            return self.selection.current(day) or scheduled(day,"all")
        if kind=="book" and book in editions():
            return get_article(f"book_{book}_{self.position(book)}")
        if kind=="feature":
            items = [x for x in features().values() if topic=="all" or x["topic"]==topic]
            if items:
                return items[number % len(items)]
        if kind=="auto":
            for items in ([*texts().values(),*features().values()], practice().values()):
                options = self.fresh(day,level,topic,items)
                if options:
                    return get_article(options[number % len(options)]["key"])
            # With all topics enabled the long track can continue for a year.
            # Stick to the selected subject when the learner asked for one.
            if topic=="all" and level in ("B1","B2"):
                positions = dict(self.db.execute("select book,number from reader_position"))
                for code, title in editions().items():
                    n = positions.get(code,1)
                    if title["level"]==level and n<=len(title["pages"]):
                        return get_article(f"book_{code}_{n}")
        return scheduled(day,topic)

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

    def explain(self, word, curated, known, seen):
        """A translation of a word as it stands in the text. The form asked opens the card of ask."""
        first, entries = self.lib.first, self.lib.entries
        cid = first.get(word)
        base = next((b for b in bases(word) if b != word and b in first), None)
        if cid is None and base and not curated:
            cid = first[base]
        meaning = curated or (entries[cid].short if cid in entries else None)
        if not meaning:
            return None
        info = {"meaning":meaning,"focus":bool(curated),"saved":cid in known,"seen":cid in seen}
        if base and word not in first:
            info["base"] = base
        elif base and not curated and word in IRREGULAR.get(base,()):
            # The deck has found (основывать), the text often means find.
            info["other"] = {"word":base,"meaning":entries[first[base]].short}
        return info

    def glossary(self, parts, saved):
        known = self.lib.groups[saved][2] if saved in self.lib.groups else set()
        seen = set(self.lib.col.db.list("select id from cards where reps>0"))
        out = []
        for part in parts:
            words = {}
            for word in [*part["words"], *(t.lower().replace("’", "'") for t in WORD.findall(part["en"]))]:
                info = word not in words and self.explain(word, part["words"].get(word), known, seen)
                if info:
                    words[word] = info
            out.append({"en":part["en"],"ru":part["ru"],"words":words})
            if part.get("chapter"):
                out[-1]["chapter"] = part["chapter"]
        return out

    def save(self, parts, payload, saved):
        index, word = payload.get("part"), payload.get("word")
        if type(index) is not int or not 0 <= index < len(parts) or not isinstance(word, str):
            raise ValueError("Выбери слово в тексте.")
        part = parts[index]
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
        info = part["words"][word]
        cid = self.lib.first.get(word)
        if cid is None and not info["focus"]:
            cid = self.lib.first[info["base"]]
        if cid is None:
            # A curated word outside the original deck gets one contextual Basic note.
            col = self.lib.col
            sentence, match = next((s, spot(word, s)) for s in [*SENTENCE.split(part["en"]), part["en"]] if spot(word, s))
            model = col.models.get(col.db.scalar("select mid from notes limit 1"))
            note = col.new_note(model)
            note["Front"] = (html.escape(sentence[:match.start()]) + "<b>" + html.escape(match[0]) +
                             "</b>" + html.escape(sentence[match.end():]))
            note["Back"] = "<b>" + html.escape(word) + "</b> — " + html.escape(info["meaning"])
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
        kind, book = self.mode()
        if action=="browse":
            return self.selection.browse(payload)
        if action in ("level","plan"):
            prefs=payload.get("plan")
            if action=="level":
                prefs={**self.selection.prefs(),"level":payload.get("level")}
                if kind!="personal" and topic!="all":
                    prefs["topics"]=[topic]
            self.selection.save(prefs)
            level,topic,saved=self.settings()
            kind,book=self.mode()
        elif action == "settings":
            level, topic = payload.get("level"), payload.get("topic")
            kind,book = payload.get("kind","auto"),payload.get("book","")
            if (level not in LEVELS or not isinstance(topic,str) or topic not in TOPICS
                or kind not in ("auto","short","feature","book") or not isinstance(book,str)
                or kind=="book" and book not in editions()):
                raise ValueError("Проверь уровень, формат и тему.")
            with self.db:
                self.selection.reset()
                self.db.execute("update reader set level=?,topic=? where id=1", (level,topic))
                self.db.execute("insert or replace into reading_mode values(1,?,?)",
                                (kind,book if kind=="book" else ""))
        elif action not in ("open","save","answer","mark","note","rate"):
            raise ValueError("Неизвестное действие.")
        current = self.current(day,level,topic)
        key = payload.get("key",current["key"]) if action not in ("settings","level","plan") else current["key"]
        article = get_article(key) if isinstance(key,str) and len(key)<=90 else None
        if not article:
            raise ValueError("Текст недоступен.")
        if action not in ("settings","open","level","plan") and (payload.get("level")!=level or "key" not in payload):
            raise ValueError("Открой текст заново. Уровень изменился.")
        parts = sections(article,level)
        material = article.get("kind","short")
        if action=="rate":
            self.selection.rate(key,level,payload.get("rating"))
        if action=="mark":
            i = payload.get("paragraph")
            if type(i) is not int or not -1<=i<len(parts):
                raise ValueError("Такого абзаца нет.")
            with self.db:
                if i==-1:
                    self.db.execute("delete from reading_bookmarks where story=?",(key,))
                else:
                    self.db.execute("insert or replace into reading_bookmarks values(?,?)",(key,i))
                    if material=="book":
                        self.db.execute("insert or replace into reader_position values(?,?)",
                                        (article["book"],article["number"]))
            return {"paragraph":i}
        if action=="note":
            note = payload.get("note")
            if not article.get("open") or not isinstance(note,str) or len(note)>1500:
                raise ValueError("Напиши до 1500 символов.")
            with self.db:
                self.db.execute("insert or replace into reading_notes values(?,?)",(key,note.strip()))
            return {"note":note.strip()}
        questions = article.get("questions") or [article["bonus"],parts[-1]]
        if action == "save":
            self.save(self.glossary(parts,saved),payload,saved)
            saved = self.settings()[2]
        if action == "answer":
            picks = payload.get("answers")
            if (not isinstance(picks,list) or len(picks)!=len(questions) or
                    any(type(x) is not int or x not in range(3) for x in picks)):
                raise ValueError("Выбери ответ на каждый вопрос.")
            score = sum(x==q["correct"] for x,q in zip(picks,questions))
            with self.db:
                inserted = self.db.execute("insert or ignore into reading_log values(?,?,?,?,?)",
                                           (day,key,level,json.dumps(picks),score))
                if inserted.rowcount:
                    self.selection.cache=None
                    record(self.db,"reading",key,score==len(questions))
                    self.db.execute("delete from reading_bookmarks where story=?",(key,))
                    if material=="book":
                        self.db.execute("""insert into reader_position values(?,?)
                            on conflict(book) do update set number=max(number,excluded.number)""",
                            (article["book"],article["number"]+1))
        row = self.db.execute("select answers,score from reading_log where day=? and story=? and level=?",
                              (day,key,level)).fetchone()
        read = {r[0] for r in self.db.execute("select distinct story from reading_log where level=?",(level,))}
        marks = dict(self.db.execute("select story,paragraph from reading_bookmarks"))
        note = self.db.execute("select note from reading_notes where story=?",(key,)).fetchone()
        fields = ("q","options","correct","why") if row else ("q","options")
        books = [{**{k:b[k] for k in ("key","level","topic","title","author","url")},
                  "total":len(b["pages"]), "position":self.position(code),
                  "read":sum(k.startswith("book_"+code+"_") for k in read)}
                 for code,b in editions().items()]
        plan=self.selection.prefs()
        catalog=index(level)
        info=catalog.get(key,{})
        suggestions=self.selection.recommend(day)
        matched=next((p for p in suggestions if p["key"]==key),{})
        return {"key":key,"title":article["title"],"today":current["key"],"topic":topic,"level":level,
                "genres":{k:v for k,v in GENRES.items() if k!="book"},"count":len(catalog),
                "genre":info.get("genre","book"),"source":article.get("source"),
                "rating":self.selection.rating(key,level),"plan":plan,"suggestions":suggestions,
                "fit":matched.get("fit") if kind=="personal" else None,
                "matches":matched.get("matches",[]),"weak":matched.get("weak",[]),
                "mode":kind,"pinned":book,"kind":material,"difficulty":article.get("level"),
                "books":books, "book":article.get("book"), "number":article.get("number"),
                "totalWords":sum(len(WORD.findall(p["en"])) for p in parts),
                "mark":marks.get(key,-1), "marked":list(marks), "note":note[0] if note else "",
                "open":article.get("open"),"glossary":article.get("glossary",{}),
                "recommendation":self.recommend(level,key,read,topic) if plan["anki"] else None,
                "topics":SUBJECTS, "parts":self.glossary(parts,saved),"section":article["topic"],
                "savedName":self.lib.groups[saved][0] if saved in self.lib.groups else "Из чтения",
                "questions":[{k:q[k] for k in fields} for q in questions],
                "answers":json.loads(row[0]) if row else None,"score":row[1] if row else None,
                "features":[{"key":k,"title":a["title"],"topic":a["topic"],"read":k in read,
                             "level":a["level"],"words":a["length"]}
                            for k,a in features().items()],
                "library":[{"key":k,"title":a["title"],"topic":a["topic"],"read":k in read}
                           for k,a in stories().items()]}
