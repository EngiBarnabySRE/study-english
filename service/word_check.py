"""Judge a typed word or sentence. A near answer gets another try instead of a mistake."""
from difflib import SequenceMatcher
import re

from .coursebook import SAME, forms, matches, moved, spelled, words
from .forms import forms as inflections
from .library import normal

RIGHT, NEAR, WRONG = "right", "near", "wrong"
PART = re.compile(r"\b(?:сущ|гл|прил|нареч|предл|мест|числ|союз|межд|фраз|мн|ед|разг|книжн|амер|брит|част|артикль)\b\.?")
ARTICLE = re.compile(r"^(?:to|a|an|the) (?=\w)")
SOUND = re.compile(r"/([^/\s<>][^/<>]*)/")


def text(s):
    return normal(re.sub("[’‘ʼ]", "'", s)).strip(" .?!…,;:\"“”")


def senses(meaning):
    """Russian meanings of a card with their notes: «одалживать (у кого-то); ряд» → {одалживать: у кого-то, ряд: ''}."""
    result = {}
    for part in re.split(r"[,;/—:](?![^()]*\))", normal(meaning)):
        # Skip editorial notes such as «(амер.)» and «(в списке — borrowed)».
        note = " ".join(n for n in re.findall(r"\(([^()]*)\)", part) if not re.search("[a-z]", n) and not PART.search(n))
        part = PART.sub(" ", re.sub(r"\([^()]*\)", " ", part))
        part = " ".join(re.sub(r"[^а-я -]", " ", part).split())
        if part:
            result.setdefault(part, note)
    return result


def meaning(entry):
    """The Russian part of the card header without notes about the original word list."""
    return re.sub(r"\s*\([^()]*в списке[^()]*\)", "", entry.short).strip()


def sound(entry, raw=False):
    """Transcription from the card header. Without stress marks it finds homophones."""
    found = SOUND.search(entry.index)
    if not found:
        return ""
    return found[1] if raw else re.sub(r"[.ˌˈ ]", "", found[1])


def variants(target):
    """Spellings of one heading: an optional part in brackets may be left out."""
    result = {text(target), text(re.sub(r"\([^()]*\)", "", target)), text(re.sub(r"[()]", "", target))}
    return {" ".join(v.split()) for v in result if v}


def same(answer, target, heading=True):
    """The same words, whatever the contraction, the spelling and the leading article."""
    given = [text(answer)]
    wanted = list(variants(target))
    if heading:
        given += [ARTICLE.sub("", s, count=1) for s in given if ARTICLE.match(s)]
        wanted += [ARTICLE.sub("", s, count=1) for s in wanted if ARTICLE.match(s)]
    return any(matches(words(spelled(a)), words(spelled(w))) for a in given for w in wanted)


def distance(a, b):
    """Typing slips between two words. Swapped neighbours count once."""
    rows = [list(range(len(b) + 1))]
    for i, x in enumerate(a, 1):
        row = [i]
        for j, y in enumerate(b, 1):
            best = min(rows[-1][j] + 1, row[-1] + 1, rows[-1][j - 1] + (x != y))
            if i > 1 and j > 1 and x == b[j - 2] and a[i - 2] == y:
                best = min(best, rows[-2][j - 2] + 1)
            row.append(best)
        rows.append(row)
    return rows[-1][-1]


def slip(answer, target):
    size = len(target)
    return size > 3 and 0 < distance(answer, target) <= (1 if size < 8 else 2)


class WordCheck:
    """Knows which cards share a meaning or a sound."""

    def __init__(self, library):
        self.library = library
        self._stamp = None

    def _refresh(self):
        entries = self.library.entries
        stamp = len(entries), next(iter(entries), 0), next(reversed(entries), 0)
        if stamp == self._stamp:
            return
        self._stamp = stamp
        self.senses = {cid: senses(entry.short) for cid, entry in entries.items()}
        self.meaning, self.sounds = {}, {}
        for cid, entry in entries.items():
            for sense in self.senses[cid]:
                self.meaning.setdefault(sense, set()).add(cid)
            if key := sound(entry):
                self.sounds.setdefault(key, set()).add(cid)

    def alike(self, cid):
        """Cards with at least one meaning in common."""
        self._refresh()
        found = set()
        for sense, note in self.senses.get(cid, {}).items():
            # «у кого-то» and «кому-то» make borrow and lend different.
            found |= {other for other in self.meaning[sense] if not note or not self.senses[other][sense]
                      or set(note.split()) & set(self.senses[other][sense].split())}
        return found - {cid}

    def homophones(self, cid):
        self._refresh()
        return self.sounds.get(sound(self.library.entries[cid]), set()) - {cid}

    def _find(self, answer, cids, inflected):
        for cid in cids:
            word = text(self.library.entries[cid].word)
            if same(answer, word) or inflected and " " not in word and len(word) > 2 and answer in inflections(word):
                return cid
        return None

    def word(self, cid, answer, target, inflected=False):
        """Compare with the card. `inflected` means a gap that wants a particular form."""
        if same(answer, target, heading=not inflected):
            return RIGHT, ""
        entry = self.library.entries[cid]
        given = text(answer)
        if inflected:
            word = text(entry.word)
            if given == word or " " not in word and len(word) > 2 and given in inflections(word):
                return NEAR, "Слово верное. Проверь его форму в этом предложении."
        else:
            given = ARTICLE.sub("", given, count=1)
        twin = self._find(given, self.alike(cid), inflected)
        if twin is not None or matches(forms(answer), forms(target)):
            return NEAR, f"По смыслу «{given}» подходит. На карточке другое слово, попробуй вспомнить его."
        if any(slip(given, text(v)) for v in variants(target)):
            return NEAR, "Почти. Проверь написание."
        other = self.library.first.get(given)
        if other is not None and other != cid:
            return WRONG, f"{self.library.entries[other].word} — {meaning(self.library.entries[other])}"
        return WRONG, ""

    def heard(self, cid, answer, target):
        if same(answer, target):
            return RIGHT, ""
        given = text(answer)
        if self._find(given, self.homophones(cid), False) is not None:
            return NEAR, "Звучит так же, но это другое слово. Здесь нужно другое написание."
        if any(slip(given, text(v)) for v in variants(target)):
            return NEAR, "Почти. Послушай ещё раз и проверь написание."
        return WRONG, ""


def sentence(answer, target):
    """Compare whole sentences. Returns the verdict and the target words that were missed."""
    given = forms(answer)
    if any(matches(given, forms(v)) for v in (target, *moved(target))):
        return RIGHT, []
    shown = target.split()
    # A contraction gives several words, so keep where each of them came from.
    pieces = [(i, word) for i, raw in enumerate(shown) for word in forms(raw)]
    kept = set()
    for block in SequenceMatcher(None, given, [word for _, word in pieces], autojunk=False).get_matching_blocks():
        kept.update(range(block.b, block.b + block.size))
    missed = sorted({i for n, (i, _) in enumerate(pieces) if n not in kept})
    share = len(kept) / max(1, len(pieces))
    return (NEAR if share >= 0.6 else WRONG), missed
