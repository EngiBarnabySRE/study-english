"""Hand-written cards of the vocabulary extension. The text lives in cards_<level>.txt.

Every card is a block of lines. The first character says what the line is:

    @word|heading with parts of speech|front sentence with ~ for the word, or - to keep the old one|its translation
    ~a remark after the pronunciation (homophones, forms, silent letters)
    *one weak point worth a bold line
    1 Meaning|an example=its translation|another example=its translation
    !the trap|right|wrong
    #Theme|word=what sets it apart|neighbour=what sets it apart
"""
import html
from pathlib import Path
import re

SOURCES = [Path(__file__).with_name(f"cards_{level}.txt") for level in ("a1", "a2", "b1", "b2", "c1", "c2")]
PARTS = "сущ.", "гл.", "прил.", "нареч.", "предл.", "союз", "мест.", "числ.", "межд."
HEADING, MEANINGS, NEIGHBOURS = 130, 4, (3, 5)


def pair(text, line):
    english, separator, russian = text.partition("=")
    if not separator or not english.strip() or not re.search("[а-яё0-9]", russian, re.I):
        raise ValueError("Нужен перевод: " + line)
    return english.strip(), russian.strip()


def read(paths=SOURCES):
    cards, card = {}, None
    for line in "\n".join(path.read_text("utf8") for path in paths).splitlines():
        if not line.strip() or line.startswith("//"):
            continue
        mark, cells = line[0], line[1:].strip().split("|")
        if mark == "@":
            word, heading, front, translation = cells
            if word in cards:
                raise ValueError("Повтор карточки " + word)
            card = cards[word] = dict(word=word, heading=heading, front=None if front == "-" else front,
                                      translation=translation, remark="", weak="", meanings=[], trap=None, theme=None)
        elif mark == "~":
            card["remark"] = "|".join(cells)
        elif mark == "*":
            card["weak"] = "|".join(cells)
        elif mark == "!":
            title, right, wrong = cells
            card["trap"] = title, right, wrong
        elif mark == "#":
            card["theme"] = cells[0], [pair(cell, line) for cell in cells[1:]]
        elif mark.isdigit() and int(mark) == len(card["meanings"]) + 1:
            card["meanings"].append((cells[0], [pair(cell, line) for cell in cells[1:]]))
        else:
            raise ValueError("Непонятная строка: " + line)
    for card in cards.values():
        check(card)
    return cards


def check(card):
    def wrong(reason):
        raise ValueError(f"{card['word']}: {reason}")

    label = card["heading"].split()[0]
    if label not in PARTS or len(card["heading"]) > HEADING:
        wrong("заголовок начинается с части речи и помещается в одну строку")
    if card["front"] and (card["front"].count("~") != 1 or not 6 <= len(card["front"].split()) <= 10):
        wrong("предложение на лицевой стороне")
    if not re.search("[а-яё]", card["translation"]):
        wrong("нет перевода предложения")
    if not 1 <= len(card["meanings"]) <= MEANINGS or any(len(examples) < 2 for _, examples in card["meanings"]):
        wrong("от одного до четырёх значений, у каждого два примера")
    title, items = card["theme"] or ("", [])
    if not title or not NEIGHBOURS[0] <= len(items) <= NEIGHBOURS[1] or items[0][0] != card["word"]:
        wrong("в теме от трёх до пяти слов, первое само слово")
    if len({word for word, _ in items}) != len(items):
        wrong("повтор в теме")


def bold(text):
    """Only <b> and <i> are allowed in remarks and traps."""
    return re.sub(r"&lt;(/?[bi])&gt;", r"<\1>", html.escape(text, quote=False))


def back(card, ipa, sound):
    """The answer side in the same order as the hand-made cards of the original deck."""
    escape = lambda text: html.escape(text, quote=False)
    meanings = []
    for number, (gloss, examples) in enumerate(card["meanings"], 1):
        shown = "; ".join(f'<i>"{escape(english)}"</i> — «{escape(russian.rstrip('.'))}»' for english, russian in examples)
        meanings.append((f"<b>{number}.</b> " if len(card["meanings"]) > 1 else "") + f"{escape(gloss)}: {shown}.")
    title, items = card["theme"]
    blocks = [f"<b>{card['word']}</b> {ipa} — {escape(card['heading'])}", escape(card["translation"]),
              " ".join(filter(None, [sound, bold(card["remark"])]))]
    if card["weak"]:
        blocks.append(f"<b>{escape(card['weak'])}</b>")
    blocks.append(" ".join(meanings))
    if card["trap"]:
        name, right, wrong = map(bold, card["trap"])
        blocks.append(f"<b>ГЛАВНАЯ ЛОВУШКА, {name}:</b><br>✅ {right}<br>❌ {wrong}")
    blocks.append(f"<b>{escape(title)}:</b>" + "".join(f"<br>• <b>{word}</b> — {escape(note)}" for word, note in items))
    return "<br><br>".join(blocks)
