"""The level a learner starts from. Words of the lower levels go to «Уже знаю» at once.

All words of a level get one time stamp, so a changed mind returns exactly them.
Words that the learner marked one by one, started or saved to an own set stay as they are.
"""
import time

LEVELS = ("A1", "A2", "B1", "B2", "C1", "C2")
# A learner recognises the level by its words, so every level shows a few typical ones.
EXAMPLES = {
    "A1": ("window", "late", "buy", "bread"),
    "A2": ("invite", "patient", "opinion", "knowledge"),
    "B1": ("inspire", "jealous", "rapidly", "weird"),
    "B2": ("reluctant", "crucial", "vacant", "estimate"),
    "C1": ("scrutiny", "plausible", "undermine", "lethal"),
    "C2": ("ephemeral", "eminent", "canny", "reconcile"),
}


def init(db):
    db.execute("create table if not exists skipped_levels(level text primary key, stamp integer not null)")


def chosen(db):
    """None means that the learner has not been asked yet."""
    row = db.execute("select value from preferences where key='start_level'").fetchone()
    return LEVELS[row[0]] if row else None


def describe(library):
    words = library.by_level()
    return {"start": chosen(library.db), "levels": [
        {"level": level, "count": len(words[level]), "examples": EXAMPLES[level]} for level in LEVELS if words[level]]}


def choose(library, level):
    if level not in LEVELS:
        raise ValueError("Такого уровня нет.")
    db, words = library.db, library.by_level()
    start = LEVELS.index(level)
    skipped = dict(db.execute("select level, stamp from skipped_levels"))
    fresh = library.fresh()
    for place, name in enumerate(LEVELS):
        marked = [cid for cid, stamp in library.known.items() if stamp == skipped.get(name)]
        if place < start and not marked:
            stamp = max(time.time_ns() // 1_000_000, max(library.known.values(), default=0)) + 1
            # Write the stamp first. If the next step is interrupted, choosing the level again completes it.
            with db:
                db.execute("insert or replace into skipped_levels values(?,?)", (name, stamp))
            library.mark([cid for cid in words[name] if cid in fresh and cid not in library.mine], stamp)
        elif place >= start and name in skipped:
            library.mark(marked, None)
            with db:
                db.execute("delete from skipped_levels where level=?", (name,))
    with db:
        db.execute("insert or replace into preferences values('start_level',?)", (start,))
    below = {prefix + name.lower() for name in LEVELS[:start] for prefix in ("level_", "mix_")}
    if library.needs_choice or library.active in below:
        library.edit("study", "all", "", None, None)
