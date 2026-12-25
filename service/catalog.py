"""Read-only material shared by all learners. Personal data lives in Reading."""
from datetime import date
from functools import lru_cache
import gzip
import hashlib
import json
from pathlib import Path
import re

from .authored import texts

ROOT = Path(__file__).parent
LEVELS = ("A1", "A2", "B1", "B2")
TOPICS = {"all":"Все темы", "life":"Жизнь", "travel":"Путешествия", "work":"Работа",
          "nature":"Природа", "tech":"Технологии и IT", "music":"Музыка", "science":"Наука",
          "team":"В команде", "art":"Искусство", "space":"Космос", "city":"Город",
          "mystery":"Загадки", "animals":"Животные", "food":"Еда", "history":"История",
          "sea":"Море", "hobby":"Увлечения", "language":"Языки", "gardens":"Сад и огород",
          "sport":"Спорт", "rail":"Поезда", "outdoors":"Походы", "design":"Дизайн и изобретения",
          "family":"Семья"}
WORD = re.compile(r"[A-Za-z]+(?:['’][A-Za-z]+)*")


def tokens(text):
    return {w.lower().replace("’","'") for w in WORD.findall(text)}


def quiz(key, text, word, meaning, choices):
    """A cloze drawn from this story. Keep order stable even after app restarts."""
    gap = re.sub(r"\b"+re.escape(word)+r"\b","____",text,count=1,flags=re.I)
    options = [word] + list(choices[:2])
    options.sort(key=lambda w: hashlib.sha256((key+w).encode()).digest())
    return dict(q="Какое слово было в тексте?\n"+gap, options=options, correct=options.index(word),
                why=word+" — "+meaning+".")


@lru_cache(maxsize=1)
def stories():
    library = {}
    for name in ("life","travel","work"):
        for item in json.loads((ROOT/f"reading_{name}.json").read_text("utf8")):
            library[item["key"]] = {**item,"topic":name}
    rows = []
    for name in ("blue","green","gold"):
        for line in (ROOT/f"{name}.txt").read_text("utf-8-sig").splitlines():
            if line.strip():
                rows.append(line.split("|"))
    pairs = [pair.split("=",1) for r in rows for pair in r[6:]]
    # Limit distractors to other words in the same material. They must never
    # occur in this story or be identical to the answer.
    for i,(topic,title,a,ra,b,rb,one,two) in enumerate(rows):
        key = "mini_" + topic + "_" + hashlib.sha256(title.encode()).hexdigest()[:10]
        parts = []
        vocabulary = tokens(a+" "+b)
        for j,(en,ru,pair) in enumerate(((a,ra,one),(b,rb,two))):
            word,translation = pair.split("=",1)
            choices = []
            for step in range(1,len(pairs)):
                other, meaning = pairs[(i*2+j+step*7)%len(pairs)]
                if other not in vocabulary and other not in choices and meaning!=translation:
                    choices.append(other)
                    if len(choices)==2:
                        break
            parts.append(dict(en=en, ru=ru, words={word:translation},
                              **quiz(key+str(j),en,word,translation,choices)))
        library[key] = dict(key=key,topic=topic,title=title,parts=parts,bonus=parts[0],mini=True)
    return library


def sections(item,level):
    if item.get("mini") or item.get("kind"):
        return item["parts"]
    return item["parts"][:LEVELS.index(level)+1]


@lru_cache(maxsize=40)
def scheduled(day, topic):
    groups = [[s for s in stories().values() if s["topic"] == k]
              for k in TOPICS if k != "all" and topic in ("all", k)]
    ordered = [g[i] for i in range(max(map(len,groups))) for g in groups if len(g)>i]
    return ordered[date.fromisoformat(day).toordinal() % len(ordered)]


@lru_cache(maxsize=4)
def story_words(level):
    return {k: frozenset(tokens(" ".join(p["en"] for p in sections(s,level)))) for k,s in stories().items()}


@lru_cache(maxsize=1)
def features():
    items = {}
    for path in sorted(ROOT.glob("features_*.json")):
        for article in json.loads(path.read_text("utf-8-sig")):
            key = "feature_"+article["topic"]
            if key in items:
                raise ValueError("Duplicate magazine id: "+key)
            glossary = article["glossary"]
            parts = []
            for en in article["paragraphs"]:
                words = tokens(en)
                parts.append(dict(en=en, ru="", words={w:v for w,v in glossary.items() if w in words}))
            items[key] = {**article, "kind":"feature","key":key,"parts":parts,
                          "length":sum(len(WORD.findall(p["en"])) for p in parts)}
    return items


@lru_cache(maxsize=1)
def editions():
    path = ROOT/"books.json.gz"
    if not path.is_file():
        return {}
    with gzip.open(path,"rt",encoding="utf8") as src:
        return json.load(src)


@lru_cache(maxsize=32)
def book_part(key):
    m = re.fullmatch(r"book_([a-z]+)_([1-9]\d{0,3})",key)
    if not m or m[1] not in editions():
        return None
    book = editions()[m[1]]
    number = int(m[2])
    if number > len(book["pages"]):
        return None
    pages = book["pages"][number-1]
    parts = [dict(en=t,ru="",words={},chapter=ch if i==0 or ch!=pages[i-1][0] else None)
             for i,(ch,t) in enumerate(pages)]
    questions = []
    for half in (pages[:max(1,len(pages)//2)],pages[len(pages)//2:]):
        # Reconstruct two short, verbatim passages from separate halves.
        candidates = [s for _,line in half for s in re.split(r"(?<=[.!?])\s+",line)
                      if 8 <= len(WORD.findall(s)) <= 32]
        if not candidates:
            candidates = [" ".join(half[0][1].split()[:24])]
        best = min(candidates,key=lambda t: abs(len(t.split())-16))
        words = list(dict.fromkeys(w for w in WORD.findall(best) if w.islower() and len(w)>3))
        if len(words)<3:
            words = list(dict.fromkeys(WORD.findall(best)))
        if len(words)<3:
            raise ValueError(key)
        word = words[len(words)//2]
        gap = re.sub(r"(?<![A-Za-z])"+re.escape(word)+r"(?![A-Za-z])","____",best, count=1)
        options = [word]+[w for w in words if w!=word][:2]
        options.sort(key=lambda w:hashlib.sha256((key+w).encode()).digest())
        questions.append(dict(q="Which word belongs in the gap?\n"+gap,options=options,
                              correct=options.index(word),why=best))
    return dict(kind="book",key=key,book=book["key"],level=book["level"],title=book["title"],
                topic=book["topic"],number=number,parts=parts,questions=questions,
                open="What changed in this passage? Describe it in your own words and give one detail from the text.")


def get_article(key):
    from .reader_pool import practice_article
    return texts().get(key) or stories().get(key) or features().get(key) or book_part(key) or practice_article(key)
