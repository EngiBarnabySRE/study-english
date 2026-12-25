"""Build the optional Telegram deck extension entirely offline. No profile writes."""
from collections import Counter
import gzip
import html
import json
from pathlib import Path
import re
import sqlite3
import zipfile
from lemminflect import getAllInflections
from wordfreq import top_n_list
from pronunciation import pronounce
import basic_cards

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
POS = dict(n="сущ.", v="гл.", a="прил.", r="нареч.", p="предл.", c="союз",
           d="мест.", m="числ.", i="межд.", u="част.")
TAGS = dict(n="noun", v="verb", a="adj", r="adv", p="prep", c="conj",
            d="pron", m="num", i="interj", u="part")
FORMS = {
    "overthrow":"Формы overthrow — overthrew — overthrown.",
    "be":"Формы am, is, are — was, were — been.",
    "get":"Формы get — got — gotten (США), got (Британия).",
    "can":"О прошлом умении говорят could, о будущем — will be able to.",
    "must":"Для прошедшего времени обычно используют had to.",
    "should":"После should ставим глагол без to.",
    "beware":"Часто в предупреждениях. Перед предметом опасности ставим of.",
    "read":"Формы read /riːd/ — read /red/ — read /red/. Написание совпадает.",
    "go":"Формы go — went — gone.",
    "person":"Обычная форма множественного числа — people.",
    "child":"Во множественном числе children.",
    "woman":"Во множественном числе women /ˈwɪmɪn/.",
    "man":"Во множественном числе men.",
    "pants":"В значении «брюки» употребляется во множественном числе. Одна пара — a pair of pants.",
    "trousers":"Употребляется во множественном числе. Одна пара — a pair of trousers.",
    "according to":"Если выражаешь своё мнение, обычно говорят in my opinion.",
}
# Only add a second sense where it illuminates a common distinction.
EXTRA = {
    "get": ("становиться", "get cold", "get ready"),
    "take": ("занимать время", "take an hour", "How long does it take?"),
    "have": ("есть, пить", "have lunch", "have a cup of tea"),
    "can": ("просить разрешения", "Can I come in?", "Can we sit here?"),
    "do": ("заниматься какой-либо деятельностью", "do yoga", "do research"),
    "use": ("расходовать", "use less water", "use more energy"),
    "read": ("понимать по внешним признакам", "read her expression", "read the room=понимать настроение собравшихся"),
    "go": ("становиться, переходить в состояние", "go quiet", "go wrong=пойти не так"),
    "make": ("вызывать состояние", "make me laugh", "make someone happy"),
    "see": ("понимать", "I see your point", "Do you see what I mean?"),
    "give": ("проводить, устраивать", "give a talk", "give a concert"),
    "come": ("наступать, приходить о времени", "when spring comes", "The time has come"),
    "put": ("выражать словами", "put it politely", "put it another way"),
    "show": ("доказывать, свидетельствовать", "The data show a clear trend", "The results show improvement"),
    "hold": ("проводить мероприятие", "hold a meeting", "hold an election"),
    "start": ("заводить, запускать", "start the engine", "start a program"),
    "stop": ("останавливать движение", "stop a car", "stop the train"),
    "tell": ("различать", "tell the difference", "tell the twins apart=различать близнецов"),
    "look": ("выглядеть", "look tired", "look happy"),
    "play": ("игра как процесс", "learn through play", "time for play"),
    "care": ("придавать значение", "care about the result", "I don't care=Мне всё равно"),
    "day": ("светлое время суток", "day and night", "during the day"),
    "room": ("свободное место", "make room for someone", "There is room for two"),
    "hand": ("помощь", "give me a hand", "lend a hand"),
    "case": ("футляр, чехол", "a phone case", "a violin case"),
    "party": ("вечеринка", "a birthday party", "throw a party=устроить вечеринку"),
    "story": ("этаж здания в американском английском", "a two-story house", "a building with five stories"),
    "school": ("направление, течение", "a school of thought", "the Italian school of painting"),
    "head": ("руководитель", "head of department", "the head of the team"),
    "heart": ("самая суть, центр", "in the heart of the city", "the heart of the problem"),
    "body": ("основная часть", "the body of the email", "the main body of the report"),
    "character": ("письменный знак, символ", "a special character", "a limit of 100 characters"),
}
WORD = re.compile(r"[A-Za-z]+(?:['’-][A-Za-z]+)*")


def seed_terms(path, variants, fronts):
    # Only the trusted, empty legacy seed. Copy neither the notes nor their identifiers.
    db=sqlite3.connect(":memory:")
    with zipfile.ZipFile(path) as package:
        db.deserialize(package.read("collection.anki21"))
    fields=db.execute("select flds from notes").fetchall()
    if len(fields)!=5542 or db.execute("select count(*) from revlog").fetchone()[0]:
        raise ValueError("Use the original 5542-card fresh seed")
    db.close()
    for fields, in fields:
        front,back=fields.split("\x1f",1)
        header=re.search(r"<b>(.*?)</b>",back,re.I)[1]
        word=" ".join(html.unescape(re.sub("<[^>]*>", "",header)).casefold().split())
        fronts.setdefault(word, []).append(front)
    variants.update({word:fs for word,fs in fronts.items() if len(fs)>1})
    if len(fronts)!=5419 or len(variants)!=119:
        raise ValueError("Unexpected seed headings")
    return set(fronts)


def revisions(fronts, variants, cards):
    edits={}
    for card in cards:
        fronts[card["word"]]=[card["front"]]
    # Ship exact seed matches in the private pack. Preserve unrelated examples.
    for line in (HERE/"front_revisions.txt").read_text("utf8").splitlines():
        word, prefix, replacement = line.split("|")
        original, = [f for f in fronts[word] if f.startswith(prefix)]
        edits.setdefault(word, {})[original] = replacement
        if word in variants:
            variants[word].append(replacement)
    return edits


def authored():
    entries={}
    for n in range(3):
        for line in (HERE/f"lexicon_{n}.txt").read_text("utf8").splitlines():
            if line.startswith("#"):
                topic=line[1:]
                group=[]
                continue
            word,definition,front,a,b=line.split("|")
            pos,gloss=definition.split(" ",1)
            if word in entries or pos not in POS or not gloss.strip() or not topic:
                raise ValueError(line)
            group.append((word,gloss))
            entries[word]=(pos,gloss,front,a,b,topic,group)
    return entries


def inflections(word, pos):
    if word in FORMS:
        return FORMS[word]
    if pos!="v":
        return ""
    variants=getAllInflections(word,upos="VERB")
    past=variants.get("VBD",())
    part=variants.get("VBN",past)
    if not past or not part:
        return ""
    return "Формы " + " — ".join([word,past[0],part[0]])+"."


def example(text):
    en,_,ru=text.partition("=")
    return [en.strip(),ru.strip()] if ru.strip() else [en.strip()]


def build_card(word, entry, selected, rank, batch="batch_61_2026-12-16"):
    pos,gloss,template,a,b,title,group=entry
    display=word.capitalize() if word=="zen" else word
    if any(x.count("~")!=1 for x in [template,a,b]):
        raise ValueError(word)
    form=display.capitalize() if template.startswith("~") else display
    sentence=template.replace("~",form)
    if not 6<=len(WORD.findall(sentence))<=10:
        raise ValueError(sentence)
    front=html.escape(template,quote=False).replace("~","<b>"+form+"</b>")
    ipa,reading,hint=pronounce(word,pos)
    meaning=[(gloss,a.replace("~",display),b.replace("~",display))]
    if word in EXTRA:
        meaning.append(EXTRA[word])
    brief=POS[pos]+" "+"; ".join(m[0] for m in meaning)
    if len(brief)>135 or not re.fullmatch(r"/[^/]+/",ipa) or not reading or not hint:
        raise ValueError((word,brief,ipa))
    chosen=[(display,gloss)]
    idx=group.index((word,gloss))
    for w,translation in sorted(group,key=lambda row:abs(group.index(row)-idx)):
        if w!=word and len(chosen)<5:
            chosen.append(("Zen" if w=="zen" else w,translation))
    if len(chosen)<3:
        raise ValueError(title)
    forms=inflections(word,pos)
    ranked=selected if selected!=word and word!="according to" else ""
    detail=[{"gloss":m[0][0].upper()+m[0][1:],"examples":list(map(example,m[1:]))} for m in meaning]
    card=dict(word=display,front=sentence,front_form=form,ipa=ipa,pronunciation=reading,sounds=hint,forms=forms,
              gloss=brief,list_form=ranked,meanings=detail,theme=dict(title=title,items=chosen),tags="pos_"+TAGS[pos])
    escape=lambda s:html.escape(s,quote=False)
    heading="<b>"+display+"</b> "+ipa+" — "+escape(brief)
    if ranked:
        heading+=f" (в списке — {ranked})"
    sound=f"Произносится <i>{escape(reading)}</i> ({escape(hint)})."
    if forms:
        sound+=" "+escape(forms)
    definitions=[]
    for n,m in enumerate(detail,1):
        examples=[]
        for pair in m["examples"]:
            examples.append('<i>"'+escape(pair[0])+'"</i>'+(" — «"+escape(pair[1])+"»" if len(pair)>1 else ""))
        if len(set(examples))!=2:
            raise ValueError(word)
        definitions.append((f"<b>{n}.</b> " if len(detail)>1 else "")+escape(m["gloss"])+": "+"; ".join(examples)+".")
    field="<b>"+escape(title)+":</b>"+"".join("<br>• <b>"+w+"</b> — "+escape(desc) for w,desc in chosen)
    back="<br><br>".join([heading,sound," ".join(definitions),field])
    band=((rank-1)//1000)*1000
    tags=[batch,f"freq_{band}-{band+1000}",card["tags"],"engitutor_core"]
    return dict(word=word,front=front,back=back,tags=tags),card


def annotated_cards(literal, ranks, source, labels, batch):
    levels = json.loads((ROOT/"service"/labels).read_text("utf8"))
    translations = json.loads((ROOT/"service"/"translations.json").read_text("utf8"))
    previous = 12627
    for line in (HERE/source).read_text("utf8").splitlines():
        number, word, pos, gloss, sentence, ru, a, b, title, x, y = line.split("|")
        rank = int(number)
        if word in ranks or rank <= previous or literal[word] != rank:
            raise ValueError("Unexpected duplicate or frequency rank: "+word)
        if sum(word in terms for terms in levels.values()) != 1:
            raise ValueError("Expected one level: "+word)
        related = [tuple(s.split("=", 1)) for s in (x, y)]
        if len({word, *(w for w, meaning in related if w and meaning)}) != 3:
            raise ValueError("Expected two distinct related terms: "+word)
        entry = (pos, gloss, sentence, a, b, title, [(word, gloss), *related])
        note, card = build_card(word, entry, word, rank, batch)
        if not ru or translations.get(card["front"]) != ru:
            raise ValueError("Check translation for "+word)
        # Keep the short meaning on top and the example translation in the explanation.
        note["back"] = note["back"].replace("<br><br>", "<br><br>"+html.escape(ru)+"<br><br>", 1)
        card["front_translation"] = ru
        ranks[word] = previous = rank
        yield note, card


def rewrite_basics(cards, structured):
    """Replace the generated text with hand-written cards. Rank, tags and sound stay."""
    translations = json.loads((ROOT/"service"/"translations.json").read_text("utf8"))
    texts = basic_cards.read()
    places = {record["word"]: number for number, record in enumerate(structured)}
    if texts.keys() != places.keys():
        raise ValueError("Expected a hand-written text for every card: " + ", ".join(sorted(texts.keys() ^ places.keys())))
    for word, text in texts.items():
        note, record = cards[places[word]], structured[places[word]]
        if text["front"]:
            form = word.capitalize() if text["front"].startswith("~") else word
            note["front"] = html.escape(text["front"], quote=False).replace("~", "<b>"+form+"</b>")
            record["front"], record["front_form"] = text["front"].replace("~", form), form
        if translations.get(record["front"]) != text["translation"]:
            raise ValueError("Check translation for "+word)
        sound = f"Произносится <i>{html.escape(record['pronunciation'], quote=False)}</i> ({html.escape(record['sounds'], quote=False)})."
        pos = {label: code for code, label in POS.items()}[text["heading"].split()[0]]
        record["forms"] = record["forms"] or inflections(word, pos)
        if record["forms"]:
            sound += " " + html.escape(record["forms"], quote=False)
        note["tags"] = ["pos_"+TAGS[pos] if tag.startswith("pos_") else tag for tag in note["tags"]]
        note["back"] = basic_cards.back(text, record["ipa"], sound)
        title, items = text["theme"]
        record.update(gloss=text["heading"], front_translation=text["translation"], theme=dict(title=title, items=items),
                      meanings=[dict(gloss=gloss, examples=examples) for gloss, examples in text["meanings"]])


def build():
    variants={}
    fronts={}
    seed=seed_terms(ROOT/"data"/"seed.apkg", variants, fronts)
    entries=authored()
    if len(entries)!=1581 or seed & entries.keys():
        raise ValueError("Unexpected extension or repeated headings")
    english=top_n_list("en",100000)
    literal={w:i for i,w in enumerate(english,1)}
    # Treat the best rank of an inflected form as its headword's rank.
    ranks={}
    for w in sorted(seed|entries.keys()):
        forms={w}
        if w.isalpha() and w not in ("should","can","must"):
            pos=entries[w][0] if w in entries else None
            upos={"v":"VERB","n":"NOUN","a":"ADJ","r":"ADV"}.get(pos)
            if upos or pos is None:
                for inflected in getAllInflections(w,upos=upos).values():
                    forms.update(inflected)
        ranks[w]=min(literal.get(form,1_000_000) for form in forms)
    cards=[]
    structured=[]
    for line in (HERE/"vocabulary_index.tsv").read_text("utf8").splitlines():
        word,no,selected=line.split("\t")
        if literal[selected]!=int(no):
            raise ValueError("Check wordfreq version for "+word)
        ranks[word]=min(int(no),ranks[word])
        out,record=build_card(word,entries[word],selected,int(no))
        cards.append(out)
        structured.append(record)
    if len({x["word"] for x in cards})!=1581 or len({x["front"] for x in cards})!=1581 or len(ranks)!=7000:
        raise ValueError("Check extension identity")
    for note, record in annotated_cards(literal, ranks, "lexicon_advanced.txt", "advanced_levels.json", "batch_62_2026-12-17"):
        cards.append(note)
        structured.append(record)
    if len(ranks)!=7155 or len({c["front"] for c in cards})!=1736:
        raise ValueError("Expected 155 additional advanced cards")
    for note, record in annotated_cards(literal, ranks, "lexicon_unique.txt", "context_levels.json", "batch_63_2026-12-17"):
        cards.append(note)
        structured.append(record)
    if len(ranks)!=7278 or len({c["front"] for c in cards})!=1859:
        raise ValueError("Expected 123 replacement words")
    rewrite_basics(cards, structured)
    if len({c["front"] for c in cards})!=1859:
        raise ValueError("Repeated example")
    edits=revisions(fronts, variants, cards)
    raw=json.dumps(dict(ranks=ranks,cards=cards,variants=variants,edits=edits),ensure_ascii=False,separators=(",",":")).encode()
    out=ROOT/"service"/"vocabulary.json.gz"
    tmp=out.with_suffix(".tmp")
    tmp.write_bytes(gzip.compress(raw,mtime=0))
    tmp.replace(out)
    print("Headings",len(ranks),"added",len(cards),"unranked",Counter(ranks.values())[1_000_000])
    print("First",sorted(ranks,key=ranks.get)[:20])
    return structured


if __name__=="__main__":
    build()
