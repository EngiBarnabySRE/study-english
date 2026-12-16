"""Per-profile reading selection, search and private difficulty feedback."""
import json

from .catalog import LEVELS, get_article
from .personal import length_bounds, rank
from .reader_pool import GENRES, SUBJECTS, index

LENGTHS=("any","quick","normal","deep","long","3","5","10","20")


def summary(item, speed, read):
    return {k:item[k] for k in ("key","title","level","topic","genre","words")} | {
        "read":item["key"] in read,"minutes":max(1,(item["words"]+speed-1)//speed)}


def validate(obj):
    if not isinstance(obj,dict):
        raise ValueError("Проверь план чтения.")
    speed=obj.get("speed")
    if (obj.get("level") not in LEVELS or obj.get("length") not in LENGTHS or
        obj.get("difficulty") not in ("easy","comfort","challenge") or
        type(speed) is not int or not 30<=speed<=300 or type(obj.get("anki")) is not bool):
        raise ValueError("Выбери уровень, длину, сложность и скорость чтения.")
    plan={k:obj[k] for k in ("speed","level","anki","difficulty","length")}
    for field,allowed in (("topics",SUBJECTS),("genres",GENRES)):
        items=obj.get(field)
        if (not isinstance(items,list) or len(items)>len(allowed)
                or any(not isinstance(i,str) or i not in allowed for i in items)):
            raise ValueError("Проверь выбранные темы и жанры.")
        plan[field]=[x for x in dict.fromkeys(items) if x not in ("all","book")]
    return plan


class Selection:
    def __init__(self, reader):
        self.reader=reader
        self.db=reader.db
        self.db.executescript("""
            create table if not exists reading_preferences(id integer primary key, settings text);
            create table if not exists reading_feedback(
                id integer primary key, story text, level text, rating text, unique(story,level));
            create table if not exists reading_pick(id integer primary key,day text,story text);
        """)
        self.cache=None

    def prefs(self):
        level,topic,_=self.reader.settings()
        row=self.db.execute("select settings from reading_preferences where id=1").fetchone()
        plan=json.loads(row[0]) if row else dict(
            speed=80, difficulty="comfort", topics=[] if topic=="all" else [topic],
            genres=[], anki=True, length="any")
        recent = [x[0] for x in self.db.execute(
            "select rating from reading_feedback where level=? order by id desc limit 3",(level,))]
        # Two different texts in the same direction are needed for a one-level adjustment.
        adjust = 1 if recent.count("easy")>=2 else -1 if recent.count("hard")>=2 else 0
        return {**plan,"bias":adjust if plan["difficulty"]=="comfort" else 0,"level":level}

    def save(self, raw):
        plan=validate(raw)
        with self.db:
            self.db.execute("insert or replace into reading_preferences values(1,?)",
                            (json.dumps(plan),))
            self.db.execute("update reader set level=?,topic=? where id=1",
                            (plan["level"],plan["topics"][0] if len(plan["topics"])==1 else "all"))
            self.db.execute("insert or replace into reading_mode values(1,'personal','')")
            self.reset()

    def reset(self):
        self.cache=None
        self.db.execute("delete from reading_pick")

    def rate(self, key,level,rating):
        if rating not in ("easy","right","hard"):
            raise ValueError("Оцени сложность текста.")
        if not self.db.execute("select 1 from reading_log where story=? and level=? limit 1",
                               (key,level)).fetchone():
            raise ValueError("Сначала проверь ответы.")
        with self.db:
            self.db.execute("insert or replace into reading_feedback(story,level,rating) values(?,?,?)",
                            (key,level,rating))
        self.cache=None

    def rating(self,key,level):
        row=self.db.execute("select rating from reading_feedback where story=? and level=?",
                            (key,level)).fetchone()
        return row[0] if row else None

    def read(self,level):
        return {r[0] for r in self.db.execute("select distinct story from reading_log where level=?",(level,))}

    def browse(self, payload):
        plan=self.prefs()
        level=payload.get("level","all")
        genre=payload.get("genre","all")
        topic=payload.get("topic","all")
        n=payload.get("offset",0)
        query=payload.get("query","")
        unread=payload.get("unread",False)
        marked=payload.get("bookmarked",False)
        length=payload.get("length","any")
        if (not isinstance(query,str) or len(query)>100 or not isinstance(topic,str)
                or topic not in SUBJECTS or not isinstance(genre,str) or genre not in (*GENRES,"all")
                or length not in LENGTHS or level not in (*LEVELS,"all") or type(n) is not int
                or not 0<=n<=100000 or type(unread) is not bool or type(marked) is not bool):
            raise ValueError("Проверь фильтры библиотеки.")
        query=query.strip().casefold().replace("ё","е")
        chosen=plan["level"]
        speed=plan["speed"]
        bounds=length_bounds(chosen if level=="all" else level,length,speed)
        tags={r[0] for r in self.db.execute("select story from reading_bookmarks")} if marked else set()
        read=self.read(chosen)
        results=[]
        for k,item in index(chosen).items():
            if ((unread and k in read) or (marked and k not in tags) or
                level not in ("all",item["level"]) or topic not in ("all",item["topic"]) or
                genre not in ("all",item["genre"]) or not bounds[0]<=item["words"]<=bounds[1]):
                continue
            if query:
                name=" ".join((item["title"],SUBJECTS[item["topic"]],GENRES[item["genre"]]))
                if query not in name.casefold().replace("ё","е") and query not in item["tokens"]:
                    continue
            results.append(item)
        # Start at the user's level, spread out nearby recommendations by title.
        results.sort(key=lambda x:(x["level"]!=chosen,x["key"] in read,x["title"].casefold()))
        return dict(total=len(results),bounds=bounds,items=[summary(x,speed,read) for x in results[n:n+24]])

    def recommend(self,day):
        plan=self.prefs()
        reader=self.reader
        level=plan["level"]
        # Compare current grammar only when a learner has been active in that area.
        targets=set()
        if self.db.execute("select 1 from sqlite_master where type='table' and name='grammar_log'").fetchone():
            targets={k for k, in self.db.execute("""
                select lesson from grammar_sessions union select lesson from grammar_recall
                union select lesson from grammar_schedule where due<=?
                union select lesson from (select lesson from grammar_log order by id desc limit 1)""",(day,))}
        stamp=(day,reader.profile.version,json.dumps(plan,sort_keys=True),frozenset(targets))
        if self.cache and self.cache[0]==stamp:
            return self.cache[1]
        read=self.read(level)
        votes=dict(self.db.execute("select story,rating from reading_feedback where level=?",(level,)))
        catalog=index(level)
        picks=rank(reader.lib,catalog.values(),plan,day,read,votes,targets)
        items=[summary(catalog[p["key"]],plan["speed"],read)|p for p in picks]
        self.cache=(stamp,items)
        return items

    def current(self,day):
        row=self.db.execute("select story from reading_pick where id=1 and day=?",(day,)).fetchone()
        if row:
            article=get_article(row[0])
            if article:
                return article
        items=self.recommend(day)
        if not items:
            return None
        key=items[0]["key"]
        with self.db:
            self.db.execute("insert or replace into reading_pick values(1,?,?)",(day,key))
        return get_article(key)
