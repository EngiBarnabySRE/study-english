"""Reading suggestions from the current learner's Anki history. No writes."""
from datetime import date, datetime, time, timedelta
from hashlib import blake2s
import re

from .forms import forms

LEVELS = ("A1", "A2", "B1", "B2")
SIZES = ("quick", "normal", "deep", "long")
# Consecutive inclusive ranges, using the reader's level even when the
# difficulty setting nudges the suggested text up or down a level.
BOUNDS = {
    "A1": ((1, 60), (61, 100), (101, 150), (151, 250)),
    "A2": ((50, 100), (101, 200), (201, 300), (301, 500)),
    "B1": ((100, 150), (151, 350), (351, 500), (501, 800)),
    "B2": ((150, 250), (251, 500), (501, 800), (801, 1500)),
}


def length_bounds(level, length, speed):
    """Inclusive word counts. Timed requests allow 20% either side of the target."""
    if length == "any":
        return 1, 10**9
    if length in ("3", "5", "10", "20"):
        target = int(length) * speed
        return (4 * target + 4) // 5, 6 * target // 5
    if level not in BOUNDS or length not in SIZES:
        raise ValueError("Неизвестный уровень или длина текста.")
    return BOUNDS[level][SIZES.index(length)]


_IGNORE = frozenset("""
    the and but for nor yet are can could may might must should shall would will
    been being was were has have had having did does doing its his her him hers our
    ours their theirs your yours she you they them myself himself herself itself
    yourself ourselves themselves this that these those who whose whom what which
    where why how when while since until unless before after about above across
    along among around through into onto over under from with without upon between
    against during within than then too out off not all any more most much many
    each every some both other such own only just very also even now here there
    still already either neither once again few another one two never always
    often sometimes really well something anything nothing everything someone
    anyone everyone somebody anybody everybody nobody because though although
    yes please like get got gets make made said say says went gone going come came
""".split())
_WORD = re.compile(r"[a-z]{3,40}")


def _reviewed(lib, day):
    """Read introduced cards and only the last 30 study days of graded reviews."""
    col = lib.col
    cutoff = getattr(getattr(col, "sched", None), "day_cutoff", None)
    if not cutoff:
        end = date.fromisoformat(day) + timedelta(days=1)
        cutoff = datetime.combine(end, time(4)).timestamp()
    end_ms = int(cutoff * 1000)
    start_ms = end_ms - 30 * 86_400_000
    rows = col.db.all("""
        select c.id, recent.last_review, recent.last_again
        from cards c left join (
            select cid, max(id) as last_review, max(case when ease=1 then id end) as last_again
            from revlog where id>=? and id<? and ease between 1 and 4 group by cid
        ) recent on c.id=recent.cid
        where c.reps>0
    """, start_ms, end_ms)
    seen = {}
    for cid, reviewed, again in rows:
        entry = lib.entries.get(cid)
        if entry is None:
            continue
        # Token sets discard order, so they cannot establish a phrase match.
        word = entry.word.strip().lower()
        if word in _IGNORE or not _WORD.fullmatch(word):
            continue
        old_again, old_review = seen.get(word, (0, 0))
        seen[word] = max(old_again, again or 0), max(old_review, reviewed or 0)
    return seen


def _vocabulary(seen):
    # Exact entries win over inferred forms. Break collisions consistently
    # even if SQLite or a Python set returns the words in a different order.
    lookup = {word: word for word in seen}
    ordered = sorted(seen, key=lambda w: (-seen[w][0], -seen[w][1], w))
    for word in ordered:
        for form in forms(word):
            if form not in _IGNORE:
                lookup.setdefault(form, word)
    return lookup, {w: pos for pos, w in enumerate(ordered)}


def rank(lib, items, prefs, day, read, ratings, grammar=None):
    """Return at most five suggestions. Only relax filters if the intersection is empty."""
    level = prefs.get("level", "B1")
    speed = prefs.get("speed", 100)
    if type(speed) is not int or not 30 <= speed <= 300:
        raise ValueError("Скорость чтения должна быть от 30 до 300 слов в минуту.")
    length = prefs.get("length", "any")
    low, high = length_bounds(level, length, speed)
    topics = set(prefs.get("topics") or ())
    genres = set(prefs.get("genres") or ())
    goals = set(grammar or ())
    difficulty = prefs.get("difficulty", "comfort")
    # Bias is already calculated from reading feedback by the caller. Applying
    # the same votes a second time could skip an entire level.
    offset = {"easy": -1, "comfort": 0, "challenge": 1}[difficulty] + prefs.get("bias", 0)
    target = min(len(LEVELS) - 1, max(0, LEVELS.index(level) + max(-1, min(offset, 1))))
    preferred = {"easy": "easy", "comfort": "right", "challenge": "hard"}[difficulty]
    pool = []
    best = ()
    for item in items:
        words = item["words"]
        filters = (not topics or "all" in topics or item["topic"] in topics,
                   not genres or "all" in genres or item.get("genre") in genres,
                   low <= words <= high)
        # No exact match: preserve the topic first, then the genre, then size.
        if filters > best:
            pool.clear()
            best = filters
        if filters == best:
            pool.append(item)
    if not pool:
        return []

    seen = _reviewed(lib, day) if prefs.get("anki", True) and lib is not None else {}
    lookup, priority = _vocabulary(seen)
    known = set(lookup)
    weak = {word for word, (again, _) in seen.items() if again}
    recent = {word for word, (_, reviewed) in seen.items() if reviewed}
    timed = int(length) * speed if length.isdigit() else None
    candidates = []
    for item in pool:
        key, words = item["key"], item["words"]
        level_gap = abs(LEVELS.index(item["level"]) - target)
        distance = abs(words - timed) if timed else max(low - words, words - high, 0)
        aligned = bool(goals and not goals.isdisjoint(item.get("grammar") or ()))
        hits = {lookup[token] for token in known.intersection(item["tokens"])} if known else set()
        # Count a lemma once. Cap the bonuses so that very long texts cannot
        # dominate simply because they contain more distinct words.
        learning = (min(3, len(hits & weak)), min(5, len(hits & recent)), aligned, min(5, len(hits)))
        tie = blake2s((day + "|" + key).encode(), digest_size=8).digest()
        score = (-distance if not best[2] else 0, -max(0, level_gap - 1),
                 key not in read, -level_gap, item.get("full", 0), learning, ratings.get(key) == preferred, -distance, tie)
        # Retain references to the catalog, not thousands of temporary hit sets.
        candidates.append((score, item, aligned, all(best) and level_gap == 0))
    candidates.sort(key=lambda row: row[0], reverse=True)
    out, chosen = [], set()
    for _, item, aligned, fit in candidates:
        key, words = item["key"], item["words"]
        if key in chosen:
            continue
        chosen.add(key)
        hits = {lookup[token] for token in known.intersection(item["tokens"])} if known else set()
        matches = sorted(hits, key=priority.__getitem__)[:5]
        out.append(dict(key=key, matches=matches, weak=[w for w in matches if w in weak],
                        minutes=max(1, (words + speed - 1) // speed), fit=fit, grammar=aligned))
        if len(out) == 5:
            break
    return out
