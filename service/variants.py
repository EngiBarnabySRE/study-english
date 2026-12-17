"""Consolidate only known examples from the bundled seed. Keep all review logs."""
from collections import defaultdict
import json

ARCHIVE_NAME = "Архив вариантов"


def _redirect(db, aliases):
    """Move per-profile references in the same transaction as the saved choices."""
    tables = {name for name, in db.execute("select name from sqlite_master where type='table'")}
    for table, field in (("items", "list_id"), ("drill_errors", "mode")):
        if table in tables:
            db.executemany(f"insert or ignore into {table} ({field},cid) "
                           f"select {field},? from {table} where cid=?",
                           ((keep, old) for old, keep in aliases.items()))
            db.executemany(f"delete from {table} where cid=?", ((old,) for old in aliases))
    if "drill_session" in tables:
        row = db.execute("select state from drill_session where id=1").fetchone()
        if row:
            state = json.loads(row[0])
            for question in state["questions"]:
                cid = question["cid"]
                question["cid"] = aliases.get(cid, cid)
            db.execute("update drill_session set state=? where id=1", (json.dumps(state),))


def consolidate(col, db, decks, raw, manifest, edits, terms):
    # No title-only matching. A learner's own example can use the same word.
    by_word = defaultdict(list)
    updates = []
    for cid, word in terms.items():
        front = raw[cid]
        replacement = edits.get(word, {}).get(front)
        if replacement:
            note = col.get_card(cid).note()
            note["Front"] = replacement
            updates.append(note)
        if front in manifest.get(word, ()):
            by_word[word].append(cid)
    if updates:
        col.update_notes(updates)

    aliases = dict(db.execute("select cid, keep from archived_variants"))
    candidates = {cid for ids in by_word.values() for cid in ids} | aliases.keys()
    if not candidates:
        return {}, bool(updates)
    archive = col.decks.id(ARCHIVE_NAME)
    info = {cid: (did, queue, reps, ivl) for cid, did, queue, reps, ivl in
            col.db.all("select id,did,queue,reps,ivl from cards where did in (?,?,?)",
                       *decks, archive) if cid in candidates}
    aliases = {cid: keep for cid, keep in aliases.items() if cid in info and keep in terms}
    new = {}
    for ids in by_word.values():
        ids = [cid for cid in ids if cid in info and cid not in aliases]
        if len(ids) < 2:
            continue

        def priority(cid):
            did, queue, reps, ivl = info[cid]
            # On a fresh deck prefer an example of the actual headword.
            return (did != archive, reps, ivl, queue != -1, raw[cid] not in edits.get(terms[cid], {}), -cid)

        keep = max(ids, key=priority)
        new.update((cid, keep) for cid in ids if cid != keep)
    if new:
        # Journal first. Reopening after an interruption completes the Anki update.
        with db:
            db.executemany("insert into archived_variants values(?,?,?,?)",
                           ((cid, keep, *info[cid][:2]) for cid, keep in new.items()))
            _redirect(db, new)
        aliases.update(new)

    changes = []
    for cid in aliases:
        if info[cid][:2] != (archive, -1):
            card = col.get_card(cid)
            card.did = archive
            card.queue = -1
            changes.append(card)
    if changes:
        col.update_cards(changes)
    return aliases, bool(updates)
