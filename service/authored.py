"""Whole texts written for the app, with a translation of every paragraph. They live in texts/<level>.txt.

    # B1 | key | Title | topic | genre | woman or man (who reads it aloud)
    English paragraph; « / » starts a new line in chats, letters and interviews
    = Russian translation with the same number of lines
    * word or phrase from the text, in the same form = translation; another one = translation
    ? question | right answer | wrong | wrong | explanation in Russian
    > A task for writing, in English

A text has three questions. Learners' history refers to the keys, so keep them.
"""
from functools import lru_cache
import hashlib
from pathlib import Path
import re

FOLDER = Path(__file__).parent / "texts"


def spot(phrase, text):
    """Where a word or a phrase of the glossary stands in a text."""
    return re.search(r"(?<![A-Za-z'’])" + re.escape(phrase).replace("'", "['’]") + r"(?!['’]?[A-Za-z])", text, re.I)


def _lines(text):
    return text.replace(" / ", "\n")


def _question(key, line):
    q, right, *others, why = (s.strip() for s in line.split(" | "))
    options = sorted([right, *others], key=lambda s: hashlib.sha256((key + s).encode()).digest())
    return dict(q=q, options=options, correct=options.index(right), why=why)


def parse(source):
    """The articles of one file."""
    for block in re.split(r"(?m)^# ", source)[1:]:
        head, *lines = (line.strip() for line in block.splitlines() if line.strip())
        level, name, title, topic, genre, voice = (s.strip() for s in head.split(" | "))
        item = dict(key="text_" + name, kind="article", level=level, title=title, topic=topic, genre=genre,
                    voice=voice, parts=[], questions=[], open="", glossary={})
        for line in lines:
            mark, value = line[0], line[2:]
            if mark == "=":
                item["parts"][-1]["ru"] = _lines(value)
            elif mark == "*":
                item["glossary"].update(pair.split(" = ", 1) for pair in value.split("; "))
            elif mark == "?":
                item["questions"].append(_question(item["key"], value))
            elif mark == ">":
                item["open"] = value
            else:
                item["parts"].append(dict(en=_lines(line), ru="", words={}))
        for part in item["parts"]:
            part["words"] = {k.lower(): v for k, v in item["glossary"].items() if spot(k, part["en"])}
        item["glossary"] = {k.lower(): v for k, v in item["glossary"].items()}
        yield item


@lru_cache(maxsize=1)
def texts():
    found = {}
    for path in sorted(FOLDER.glob("*.txt")):
        for item in parse(path.read_text("utf8")):
            if item["key"] in found:
                raise ValueError("Duplicate text: " + item["key"])
            found[item["key"]] = item
    return found
