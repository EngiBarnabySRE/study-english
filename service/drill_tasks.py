"""Builds one exercise from one Anki card. Reads the collection and never changes it."""
from dataclasses import dataclass
from itertools import islice
import json
from pathlib import Path
import re
import secrets

from . import voice
from .library import VERBS, WORD_LEVEL, normal, plain
from .word_check import WordCheck, distance, meaning, text

EASY, MEDIUM, HARD = 1, 2, 3


@dataclass(frozen=True)
class Mode:
    name: str
    level: int
    note: str
    audio: bool = False


MODES = {
    "meaning": Mode("Выбери перевод", EASY, "Вспомни, что значит слово"),
    "choice": Mode("Выбери слово", EASY, "Найди слово по переводу"),
    "pairs": Mode("Найди пары", EASY, "Соедини слова с переводами"),
    "listen": Mode("Узнай на слух", EASY, "Послушай и выбери, что прозвучало", audio=True),
    "insert": Mode("Подбери слово", MEDIUM, "Выбери слово для предложения"),
    "letters": Mode("Собери слово", MEDIUM, "Составь слово из букв"),
    "nuance": Mode("Точное слово", MEDIUM, "Отличи слово от похожих"),
    "build": Mode("Собери предложение", MEDIUM, "Поставь части по порядку"),
    "reverse": Mode("Обратный перевод", HARD, "Напиши слово по переводу"),
    "gap": Mode("Пропуск в предложении", HARD, "Впиши слово в нужной форме"),
    "phrase": Mode("Словосочетание", HARD, "Допиши слово в живом сочетании"),
    "spell": Mode("Слово под диктовку", HARD, "Послушай слово и напиши его", audio=True),
    "dictation": Mode("Предложение под диктовку", HARD, "Послушай предложение и запиши его", audio=True),
    "translate": Mode("Самостоятельный перевод", HARD, "Переведи предложение целиком"),
}
BY_MEANING = ("reverse", "gap", "phrase")  # The learner sees the meaning and writes the word.
PICKED = ("meaning", "choice", "listen", "insert", "nuance")
PAIRS = 4
TRANSLATIONS = json.loads(Path(__file__).with_name("translations.json").read_text("utf8"))
TRANSLATIONS.update({plain(item["front"]): item["example_ru"] for item in VERBS})
RNG = secrets.SystemRandom()
RELATED = re.compile(r"•\s*<b>(.+?)</b>(.*?)(?=<br|$)", re.S)
PHRASE = re.compile(r"<i>([^<>]+)</i>\s*—\s*«([^«»<>]+)»")
LABEL = re.compile(r"\b(?:сущ|гл|прил|нареч|предл|мест|числ|союз|межд)\.\s*")
BOLD = re.compile(r"<(?:b|strong)>(.*?)</(?:b|strong)>", re.I | re.S)


def hint(entry):
    # Old card headers sometimes contain the actual inflected form in English.
    result = re.sub(r"\([^()]*[A-Za-z][^()]*\)", "", entry.short)
    result = re.split(r"[A-Za-z]", result)[0].strip(" —:;,(/")
    return result if re.search("[а-яА-ЯёЁ]", result) else ""


def brief(entry, size=64):
    """The first meanings that fit on a button, without «сущ.» and «гл.»."""
    full = re.sub(r"\([^()]*$", "", LABEL.sub("", hint(entry))).strip(" ,;")
    if len(full) > size:
        full = " ".join(re.sub(r"\([^()]*\)", "", full).split())
    result = ""
    for part in re.findall(r"[^,;]+[,;]?", full):
        if result and len(result) + len(part) > size:
            break
        result = f"{result} {part.strip()}".strip()
    return result.strip(" ,;")


def kind(entry):
    """Part of speech from the card header, for options of the same sort."""
    found = re.match(r"\s*(сущ|гл|прил|нареч|фраз)", normal(entry.short))
    return found[1] if found else ""


def ending(word, heading):
    """How the example changed the heading: «cooks» from «cook» gives s."""
    word, heading = word.lower(), heading.lower()
    if word == heading:
        return ""
    found = re.search(r"(ing|ed|s)$", word)
    return found[1] if found else "other"


def missing(sentence, word):
    return not re.search(r"(?<!\w)" + re.escape(word) + r"(?!\w)", sentence, re.I)


class Tasks:
    def __init__(self, library):
        self.library = library
        self.check = WordCheck(library)

    def fields(self, cid):
        return self.library.col.db.scalar(
            "select n.flds from notes n join cards c on c.nid=n.id where c.id=?", cid).split("\x1f", 1)

    def available(self, mode):
        if mode == "dictation":
            # Words are recorded first, whole sentences come later.
            return any(voice.find(entry.front) for entry in islice(self.library.entries.values(), 300))
        return not MODES[mode].audio or voice.ready()

    def build(self, mode, cid, pool):
        """A question with its answer, or nothing when this card does not fit the mode."""
        entry = self.library.entries[cid]
        clue = hint(entry)
        if not clue or not re.search("[a-zA-Z]", entry.word):
            return None
        question = {"mode": mode, "cid": cid, "token": secrets.token_urlsafe(16),
                    "prompt": clue, "target": entry.word, "example": entry.front}
        extra = getattr(self, "_" + mode)(cid, entry, pool)
        return None if extra is None else {**question, **extra}

    # Options -----------------------------------------------------------------

    def _others(self, cid, entry, pool, count, score=None):
        """Cards that cannot be right here: no shared meaning, the same part of speech first."""
        entries = self.library.entries
        blocked = self.check.alike(cid) | self.check.homophones(cid) | {cid}
        heading, found, used = kind(entry), [], {text(entry.word)}
        level = WORD_LEVEL.get(normal(entry.word))
        for group in (pool, list(entries)):
            sample = RNG.sample(group, min(len(group), 900 if score else 160))
            sample = [c for c in sample if c not in blocked and hint(entries[c])]
            sample.sort(key=score or (lambda c: (kind(entries[c]) != heading,
                                                 (" " in entries[c].word) != (" " in entry.word),
                                                 WORD_LEVEL.get(normal(entries[c].word)) != level)))
            for other in sample:
                if len(found) < count and text(entries[other].word) not in used:
                    found.append(other)
                    used.add(text(entries[other].word))
            if len(found) == count:
                break
        return found

    @staticmethod
    def _shuffled(right, others):
        options = list(dict.fromkeys([right, *others]))
        RNG.shuffle(options)
        return {"options": options, "target": right} if len(options) > 1 else None

    def _meaning(self, cid, entry, pool):
        right = brief(entry)
        others = [brief(self.library.entries[c]) for c in self._others(cid, entry, pool, 3)]
        result = self._shuffled(right, others)
        return result and {**result, "prompt": entry.word}

    def _choice(self, cid, entry, pool):
        return self._shuffled(entry.word, [self.library.entries[c].word for c in self._others(cid, entry, pool, 3)])

    def _listen(self, cid, entry, pool):
        if not voice.find(entry.word):
            return None
        word = text(entry.word)
        near = self._others(cid, entry, self._rhymes(word), 3, score=lambda c: (
            distance(word, text(self.library.entries[c].word)) / max(len(word), len(self.library.entries[c].word))))
        return self._shuffled(entry.word, [self.library.entries[c].word for c in near])

    def _rhymes(self, word):
        """Words of a similar length with the same beginning or ending. They are easy to mix up by ear."""
        spelling = [(c, text(e.word)) for c, e in self.library.entries.items()]
        return [c for c, w in spelling if abs(len(w) - len(word)) < 3 and w and (w[0] == word[0] or w[-2:] == word[-2:])]

    def _insert(self, cid, entry, pool):
        gap = self._gap(cid, entry, pool)
        if not gap:
            return None
        end, options = ending(gap["target"], entry.word), {}
        # Every round looks at other random cards, because few of them have the same form.
        for _ in range(8):
            for other in self._others(cid, entry, pool, 40):
                found = BOLD.search(self.fields(other)[0])
                word = plain(found[1]) if found else ""
                # «cooks» among «drive» and «paint» would give the answer away.
                if (word and ending(word, self.library.entries[other].word) == end
                        and word[0].isupper() == gap["target"][0].isupper() and text(word) != text(gap["target"])):
                    options.setdefault(text(word), word)
                if len(options) == 3:
                    break
            if len(options) == 3:
                break
            pool = ()
        result = len(options) > 1 and self._shuffled(gap["target"], list(options.values()))
        return {**gap, **result} if result else None

    def _nuance(self, cid, entry, pool):
        rows = [(plain(word), plain(note).strip(" —")) for word, note in RELATED.findall(self.fields(cid)[1])]
        rows = [(word, note) for word, note in rows if re.search("[а-яё]", note) and re.fullmatch("[A-Za-z][a-z' -]+", word)
                and len(word.split()) < 4]
        own = next((note for word, note in rows if text(word) == text(entry.word)), "")
        # The note must say more than the plain translation and must not contain the answer.
        if len(rows) < 3 or " — " not in own and "(" not in own or not missing(own, entry.word):
            return None
        result = self._shuffled(entry.word, [word for word, _ in rows if text(word) != text(entry.word)][:4])
        return result and {**result, "prompt": own, "compare": rows}

    # Building ----------------------------------------------------------------

    def _letters(self, cid, entry, pool):
        word = entry.word
        if not re.fullmatch(r"[A-Za-z]{4,12}", word):
            return None
        parts = list(word)
        for _ in range(8):
            RNG.shuffle(parts)
            if "".join(parts) != word:
                return {"parts": parts}
        return None

    def _build(self, cid, entry, pool):
        target = entry.word if cid in self.library.dialogs.values() else entry.front
        parts = self.pieces(target)
        return {"parts": parts, "target": target} if parts else None

    def pieces(self, sentence):
        """Shuffled parts that do not show where the sentence starts and ends."""
        words = sentence.rstrip(" .?!").split()
        if not 3 <= len(words) <= 36:
            return []
        if self._common(words[0]):
            words[0] = words[0][0].lower() + words[0][1:]
        width = (len(words) + 6) // 7
        parts = [" ".join(words[i:i + width]) for i in range(0, len(words), width)]
        order = parts.copy()
        for _ in range(8):
            RNG.shuffle(parts)
            if parts != order:
                return parts
        return []

    def _common(self, word):
        """Names and «I» keep their capital letter."""
        if word[:1].islower() or re.match(r"I\b|[A-Z]{2}|[AB]:", word):
            return False
        lower = getattr(self, "_lower", None)
        if lower is None:
            lower = self._lower = {w for e in self.library.entries.values() for w in re.findall(r"\b[a-z][a-z']*", e.front)}
        return word.strip(",.!?").lower() in lower

    # Typing ------------------------------------------------------------------

    def _reverse(self, cid, entry, pool):
        return {}

    def _gap(self, cid, entry, pool=()):
        raw = self.fields(cid)[0]
        matched = BOLD.search(raw)
        if not matched:
            return None
        answer = plain(matched[1])
        front = plain(raw[:matched.start()] + "___" + raw[matched.end():])
        if any(not text(word) or not missing(front, word) for word in (entry.word, answer)):
            return None
        return {"sentence": front, "target": answer}

    def _phrase(self, cid, entry, pool):
        found = []
        for english, russian in PHRASE.findall(self.fields(cid)[1]):
            english = plain(english).strip(' "“”.')
            gap = re.sub(r"(?<!\w)" + re.escape(entry.word) + r"(?!\w)", "___", english, flags=re.I)
            if gap.count("___") == 1 and 2 <= len(english.split()) <= 8 and not re.search('["“”;]', english):
                found.append((gap, plain(russian), english))
        if not found:
            return None
        gap, russian, english = RNG.choice(found)
        return {"prompt": russian, "sentence": gap, "example": english}

    def _spell(self, cid, entry, pool):
        return {} if voice.find(entry.word) else None

    def _dictation(self, cid, entry, pool):
        # The second speaker of a small dialogue makes a dictation too long.
        if not voice.find(entry.front) or not 3 <= len(entry.front.split()) <= 14 or re.match("A: ", entry.front):
            return None
        return {"target": entry.front}

    def _translate(self, cid, entry, pool):
        if entry.front in TRANSLATIONS:
            return {"prompt": TRANSLATIONS[entry.front], "translation": True, "target": entry.front}
        if cid in self.library.dialogs.values():
            return {"translation": True, "example": entry.word}
        return {"translation": False, "target": entry.front}

    # Pairs -------------------------------------------------------------------

    def _pairs(self, cid, entry, pool):
        cards = [cid]
        for other in self._others(cid, entry, pool, 12):
            if not any(other in self.check.alike(c) for c in cards):
                cards.append(other)
            if len(cards) == PAIRS:
                break
        if len(cards) < 3:
            return None
        RNG.shuffle(cards)
        order = list(range(len(cards)))
        for _ in range(8):
            RNG.shuffle(order)
            if order != sorted(order):
                break
        entries = self.library.entries
        return {"cids": cards, "words": [entries[c].word for c in cards],
                "meanings": [brief(entries[cards[i]], 46) for i in order],
                "key": [order.index(i) for i in range(len(cards))]}
