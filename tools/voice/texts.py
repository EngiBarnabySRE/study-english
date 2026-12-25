"""Everything the app can say aloud: (text, voice, kind) without repeats.

Run it from the repository root. Cards come from data/seed.apkg, which is not in Git.
"""
from pathlib import Path
import sys
import tempfile
import zlib

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from service import catalog, coursebook, reader_pool  # noqa: E402
from service.authored import texts  # noqa: E402
from service.cards import Vocabulary  # noqa: E402
from service.dialogues import SCENARIOS  # noqa: E402
from service.voice import clean  # noqa: E402

WORD = "af_heart"
CARDS = ("af_heart", "am_michael")
COURSE = ("af_bella", "am_michael", "bf_emma", "bm_george")
STORIES = ("af_bella", "bm_george", "af_heart", "am_michael", "bf_emma")
# The narrator of a new text is named in its heading. American voices know every word of LEXICON,
# so the voice stays the same to the end.
NARRATORS = {"woman": ("af_bella", "af_heart"), "man": ("am_michael", "am_fenrir")}
WOMAN, MAN, LEARNER = "af_bella", "bm_george", "am_michael"
MEN = {"Том", "Сэм", "Крис", "Сосед", "Продавец", "Врач", "Сотрудник бюро находок", "Сотрудник банка", "Менеджер зала",
       "Руководитель смены", "Дежурный администратор", "Владелец квартиры", "Водитель автобуса", "Ник", "Официант",
       "Водитель такси", "Бен", "Сотрудник проката", "Турист", "Курьер", "Мастер", "Продавец велосипеда", "Стоматолог",
       "Сосед по квартире", "Дэн", "Поставщик", "Разработчик", "Директор", "Марк", "Хирург"}


def pick(voices, text):
    return voices[zlib.crc32(text.encode()) % len(voices)]


def cards(seed):
    with tempfile.TemporaryDirectory() as folder:
        deck = Vocabulary(Path(folder) / "deck", seed)
        try:
            entries = list(deck.library.entries.values())
        finally:
            deck.close()
    for entry in entries:
        yield entry.word, WORD, "word"
    for entry in entries:
        yield entry.front, pick(CARDS, entry.front), "card"


def dialogues():
    for scene in SCENARIOS.values():
        partner = MAN if scene["role"] in MEN else WOMAN
        for node in scene["nodes"].values():
            yield node["line"], partner, "dialogue"
            for choice in node["choices"]:
                if "next" in choice or "end" in choice:
                    yield choice["say"], LEARNER, "dialogue"
                if "end" in choice:
                    yield choice["end"], partner, "dialogue"


def course():
    for key, entry in coursebook.PLAN.items():
        guide = coursebook.guide(key)
        for panel in guide.get("panels", []):
            for example in panel["examples"]:
                yield example["english"], None, "course"
        for section in guide["theory"]["sections"]:
            for block in section["blocks"]:
                if isinstance(block, dict) and "english" in block:
                    yield block["english"], None, "course"
        yield guide["theory"]["check"]["english"], None, "course"
        material = coursebook.material(key)
        for task in [*material.tasks, *material.tests, *(t for pair in material.reviews for t in pair)]:
            yield task["example"], None, "course"


def stories():
    for item in [*catalog.stories().values(), *catalog.features().values()]:
        voice = pick(STORIES, item["key"])
        for part in item["parts"]:
            yield part["en"], voice, "story"
    for item in texts().values():
        voice = pick(NARRATORS[item["voice"]], item["key"])
        for part in item["parts"]:
            yield part["en"], voice, "story"
    for key, item in reader_pool.practice().items():
        voice = pick(sum(NARRATORS.values(), ()), key)
        for part in item["paragraphs"]:
            yield part, voice, "story"


def collect(seed=Path("data/seed.apkg")):
    seen = {}
    for source in (cards(seed), dialogues(), course(), stories()):
        for text, voice, kind in source:
            text = clean(text)
            if text and text not in seen:
                seen[text] = (voice or pick(COURSE, text), kind)
    return [(text, voice, kind) for text, (voice, kind) in seen.items()]


if __name__ == "__main__":
    from collections import Counter
    import json
    items = collect()
    if len(sys.argv) > 1:
        Path(sys.argv[1]).write_text(json.dumps(items, ensure_ascii=False), "utf8")
    number, size = Counter(), Counter()
    for text, _, kind in items:
        number[kind] += 1
        size[kind] += len(text)
    for kind in number:
        print(kind, number[kind], "phrases,", size[kind], "characters")
