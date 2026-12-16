"""Optional vocabulary expansion and Anki's new-card positions for the app deck."""
from functools import lru_cache
import gzip
import json
from pathlib import Path

from anki.collection import AddNoteRequest


ARCHIVE = Path(__file__).with_name("vocabulary.json.gz")
MIN_SEED = 5000
UNRANKED = 1_000_000


@lru_cache(maxsize=1)
def _read(path, modified):
    # Share the read-only content between profiles, even on a busy server.
    with gzip.open(path, "rt", encoding="utf8") as stream:
        return json.load(stream)


def for_profile(col, decks, words, dialogs):
    if len(words) < MIN_SEED or not ARCHIVE.is_file():
        return None
    data = _read(ARCHIVE, ARCHIVE.stat().st_mtime_ns)
    # Count distinct headings in the home deck and its active study subdeck.
    # Other decks and the same word on several cards must not qualify a seed.
    ids = col.db.list("select id from cards where did in (?,?)", *decks)
    known = {words[cid] for cid in ids if cid not in dialogs}
    if len(known.intersection(data["ranks"])) < MIN_SEED:
        return None
    return data


def add_missing(col, home, cards, headings, normalize):
    # Include personal cards in the check and tolerate partially upgraded profiles.
    known = set(headings)
    pending = []
    for item in cards:
        key = normalize(item["word"])
        if key not in known:
            pending.append(item)
            known.add(key)
    if not pending:
        return False

    model = col.models.get(col.db.scalar("select mid from notes order by id limit 1"))
    requests = []
    for item in pending:
        note = col.new_note(model)
        note["Front"] = item["front"]
        note["Back"] = item["back"]
        note.tags = list(item["tags"])
        requests.append(AddNoteRequest(note, home))
    col.add_notes(requests)
    return True


def order_new(col, decks, words, dialogs, ranks):
    # A position belongs to the card, so _select can move it between sets without
    # reordering it. Exclude learning, reviews, suspended, buried and filtered cards.
    positions = dict(col.db.all("""
        select id, due from cards where did in (?,?) and type=0 and queue=0
            and reps=0 and odid=0 order by due, id
    """, *decks))

    def priority(cid):
        if cid in dialogs:
            return UNRANKED + 1
        word = words[cid]
        if " " in word:
            return UNRANKED
        return min(ranks.get(word, UNRANKED), UNRANKED)

    # Stable ties follow note order. A previous import can leave nextPos inside
    # the current range, so resolve collisions even if the order already matches.
    ordered = sorted((cid for cid in words if cid in positions), key=priority)
    if ordered == list(positions) and len(set(positions.values())) == len(ordered):
        return
    col.sched.reposition_new_cards(
        ordered, starting_from=1, step_size=1, randomize=False, shift_existing=False
    )
