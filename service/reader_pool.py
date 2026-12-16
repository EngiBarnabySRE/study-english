"""The pooled catalogue contains independent texts only, never book parts."""
from collections import Counter
from functools import lru_cache
import gzip
import hashlib
import json
import re
from urllib.parse import quote

from .catalog import ROOT, TOPICS, LEVELS, WORD, features, sections, stories, tokens

SUBJECTS = {**TOPICS, "career":"Карьера", "psychology":"Психология и привычки", "money":"Деньги и экономика",
            "relationships":"Отношения", "fantasy":"Фантастика и сказки", "education":"Учёба",
            "culture":"Культура и традиции","cinema":"Кино и анимация","adventure":"Приключения",
            "literature":"Литература"}
GENRES = {"story":"Рассказ","article":"Статья","biography":"Биография","chat":"Переписка",
          "interview":"Интервью","email":"Письмо","guide":"Инструкция","report":"Отчёт",
          "diary":"Дневник","fantasy":"Фантастика","adventure":"Приключения","mystery":"Загадка",
          "humor":"Юмор","book":"Книга"}
LITERARY = {"mystery":"mystery","adventure":"adventure","fantasy":"fantasy"}
# Hints for ranking, not claims that a grammatical analysis is unambiguous.
PATTERNS = {k:re.compile(r"\b(?:"+p+r")\b",re.I) for k,p in {
    "be_present":r"(?:he|she|it|that|this) is|(?:you|we|they) are|I am",
    "do_does":r"(?:do|does) (?:I|we|you|they|he|she|it) [a-z]+",
    "there_is_are":r"there (?:is|are)", "much_many":r"how (?:much|many)",
    "comparatives":r"(?:more [a-z]+|[a-z]+er|less [a-z]+) than",
    "present_continuous":r"(?:am|is|are) [a-z]+ing",
    "past_continuous":r"(?:was|were) [a-z]+ing",
    "present_simple":r"(?:usually|sometimes|always|often) [a-z]+s",
    "past_simple":r"(?:went|told|saw|said|wrote|found|stopped|smiled|came|asked)",
    "present_perfect":r"(?:have|has) (?:been|done|seen|found|gone|[a-z]+ed)",
    "past_perfect":r"had (?:been|done|seen|found|gone|[a-z]+ed)",
    "first_conditional":r"if [^.!?]{3,60}, [a-z]+ will",
    "passive_voice":r"(?:is|was|are|were) (?:built|written|made|taken|[a-z]+ed) by",
    "ask_tell_let_make":r"(?:asked|told) (?:him|her|them|me|us) to [a-z]+",
    "try_stop":r"(?:tried|try|stop|stopped) (?:[a-z]+ing|to [a-z]+)",
    "remember_forms":r"remember(?:ed)? (?:[a-z]+ing|to [a-z]+)",
    "past_deductions":r"(?:might|must|could|can't) have (?:been|[a-z]+ed|seen)",
    "third_conditional":r"if [^.!?]+ had [^.!?]{3,40}, [a-z]+ would have",
    "passive_infinitive":r"to be (?:made|seen|taken|[a-z]+ed)",
    "seem_perfect":r"seem(?:s|ed)? to have (?:been|[a-z]+ed)"
}.items()}


def meta(key,title,level,topic,genre,paragraphs):
    text = " ".join(paragraphs)
    return dict(key=key,title=title,level=level,topic=topic,genre=genre,
                words=len(WORD.findall(text)),tokens=frozenset(tokens(text)),
                grammar=tuple(k for k,p in PATTERNS.items() if p.search(text)))


@lru_cache(maxsize=1)
def extra():
    path = ROOT/"reader.json.gz"
    data = {}
    if path.is_file():
        with gzip.open(path,"rt",encoding="utf8") as src:
            for item in json.load(src):
                data[item["key"]] = item
    path = ROOT/"practice.txt"
    if path.is_file():
        for line in path.read_text("utf-8-sig").splitlines():
            if not line.strip():
                continue
            topic,genre,level,title,en,q,answer,b,c = (s.strip() for s in line.split("|"))
            key = "original_"+hashlib.sha256(title.encode()).hexdigest()[:14]
            data[key] = dict(key=key,topic=topic,genre=genre,level=level,title=title,
                             paragraphs=[s.strip() for s in en.split("~") if s.strip()],
                             quiz=(q,answer,b,c))
    return data


@lru_cache(maxsize=1)
def core():
    return {k:meta(k,x["title"],x["level"],x["topic"],x.get("genre","story"),x["paragraphs"])
            for k,x in {**extra(),**features()}.items()}


@lru_cache(maxsize=4)
def index(level):
    all_items = {}
    for k,x in stories().items():
        simple = sections(x,level)
        label = "A1" if x.get("mini") or level=="A1" else "A2"
        all_items[k]=meta(k,x["title"],label,x["topic"],LITERARY.get(x["topic"],"story"),
                          [p["en"] for p in simple])
    all_items.update(core())
    return all_items


def source(row):
    key=row["key"]
    if key.startswith("wiki_"):
        return {"url":"https://simple.wikipedia.org/wiki/"+quote(row["title"].replace(" ","_"),safe=""),
                "title":"Simple English Wikipedia",
                "notice":"Авторы статьи · архив 01.11.2023 · текст сокращён и отформатирован для чтения.",
                "license":"CC BY-SA 4.0","licenseUrl":"https://creativecommons.org/licenses/by-sa/4.0/"}
    if key.startswith("ss_"):
        return {"url":"https://huggingface.co/datasets/SimpleStories/SimpleStories",
                "title":"SimpleStories","notice":"Finke и соавторы, 2025. История создана языковой моделью. Заголовок и задания добавлены в приложении.",
                "license":"MIT","licenseUrl":"/api/reading/license"}
    return None


def choice(key,q,answer,b,c,why):
    options = sorted([answer,b,c],key=lambda x:hashlib.sha256((key+x).encode()).digest())
    return dict(q=q,options=options,correct=options.index(answer),why=why)


def exercises(row):
    # Stable across restarts. A second quiz on the very same day can be
    # replayed without changing the order of answers.
    key = row["key"]
    paragraphs=row["paragraphs"]
    counts=Counter(w.lower() for w in WORD.findall(" ".join(paragraphs)) if w.isalpha() and len(w)>3)
    avoid=set("this that then with their there were they which from than some when went also have been what very would about could these other people after most many before into said them like time more where just".split())
    candidates=[]
    for paragraph in paragraphs:
        for s in re.split(r"(?<=[.?!])\s+(?=[A-Z“\"‘])",paragraph):
            words=WORD.findall(s)
            if not 5<=len(words)<=42:
                continue
            options=[w for w in words if w.islower() and w.isalpha() and len(w)>=4 and w not in avoid and words.count(w)==1]
            if options:
                target=max(options,key=lambda w:(min(counts[w],4),min(len(w),8)))
                candidates.append((s,target))
    questions=[]
    if row.get("quiz"):
        q,a,b,c=row["quiz"]
        questions.append(choice(key,q,a,b,c,a))
    for i,group in enumerate([candidates[:max(1,len(candidates)//2)],candidates[len(candidates)//2:]]):
        for sentence,answer in sorted(group,key=lambda v:abs(14-len(v[0].split()))):
            if len(questions)>=2:
                break
            if any(answer in x["options"] for x in questions):
                continue
            alternatives=[w for w in counts if w not in avoid and w not in tokens(sentence)]
            if len(alternatives)<2:
                continue
            alternatives.sort(key=lambda w:(w[-2:]!=answer[-2:],abs(len(w)-len(answer))))
            gap = re.sub(r"(?<![A-Za-z’'])"+answer+r"(?![A-Za-z’'])","____",sentence,count=1)
            if gap==sentence:
                continue
            questions.append(choice(key+str(i),"Which word was in the text?\n"+gap,answer,*alternatives[:2],sentence))
            break
    if len(questions)<2:
        for line in paragraphs:
            words=WORD.findall(line)
            for answer in sorted(set(words),key=lambda w:(-len(w),w)):
                if len(answer)<3 or not answer.isalpha() or words.count(answer)>1:
                    continue
                if any(answer in q["options"] for q in questions):
                    continue
                other=sorted(w for w in counts if w!=answer.lower())
                if len(other)<2:
                    continue
                gap=re.sub(r"\b"+answer+r"\b","____",line,count=1)
                questions.append(choice(key+str(len(questions)),"Which word was in the text?\n"+gap,
                                        answer,*other[:2],line))
                if len(questions)==2:
                    return questions
    return questions


@lru_cache(maxsize=64)
def extra_article(key):
    row=extra().get(key)
    if row is None:
        return None
    prompts={"biography":"Which event do you think shaped this person's life most? Explain your choice.",
             "article":"Which detail surprised you? Explain it to a friend in two sentences.",
             "email":"How would you reply to this email? Write a short answer.",
             "chat":"What would you say next in this conversation?",
             "interview":"What follow-up question would you ask, and why?",
             "guide":"Which step would you try first? Explain your answer.",
             "report":"What is the main finding, and what would you do next?"}
    return dict(key=key,kind="article",title=row["title"],level=row["level"],topic=row["topic"],
                genre=row["genre"],source=source(row),questions=exercises(row),
                parts=[dict(en=p,ru="",words={}) for p in row["paragraphs"]],
                open=prompts.get(row["genre"],"What would you have done differently in this story? Give one reason."))
