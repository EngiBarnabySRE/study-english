"""The Android app works without a network and keeps a copy of the learner's data.

One exchange does two things. First it applies what the learner did on the phone, then it sends back
every row that has changed here since the phone's last visit. Rows of sets.sqlite are followed by
triggers, cards and reviews by comparison with what the phones already have.

When a row was changed on both sides, the server decides: a later change wins, and a finished lesson is
never replaced by one that was only opened. The phone then gets the row back as it stays here.
"""
import json
import math
import re
import secrets
import sqlite3
import time
from zlib import crc32

from anki import cards_pb2

from . import activity
from .library import ALL, KNOWN_STAMP, SECTIONS, WORD_LEVEL, normal

# Key columns, other columns. A key never changes, so it names the row on every device.
TABLES = {
    "preferences": (("key",), ("value",)),
    "sets": (("id",), ("name",)),
    "items": (("list_id", "cid"), ()),
    "skipped_levels": (("level",), ("stamp",)),
    "activity": (("day", "area", "item"), ("attempts", "correct")),
    "drill_session": (("id",), ("state",)),
    "drill_errors": (("mode", "cid"), ()),
    "drill_words": (("cid",), ("step", "day")),
    "grammar_lesson_session": (("lesson",), ("token", "state")),
    "grammar_lesson_attempts": (("lesson", "run", "position"),
                                ("task", "skill", "kind", "review", "retry", "day", "gap", "answer", "correct")),
    "grammar_diary": (("id",), ("lesson", "task", "place", "day", "answer", "correct")),
    "dialogue_sessions": (("scenario",), ("token", "picks", "finished", "touched")),
    "reader": (("id",), ("level", "topic", "saved_set")),
    "reading_mode": (("id",), ("kind", "book")),
    "reader_position": (("book",), ("number",)),
    "reading_bookmarks": (("story",), ("paragraph",)),
    "reading_notes": (("story",), ("note",)),
    "reading_log": (("day", "story", "level"), ("answers", "score")),
    "reading_preferences": (("id",), ("settings",)),
    "reading_feedback": (("story", "level"), ("rating",)),
    "reading_pick": (("id",), ("day", "story")),
}
CARD = ("type", "queue", "due", "ivl", "factor", "reps", "lapses", "left", "data")
LOG = ("cid", "ease", "ivl", "lastIvl", "factor", "time", "type")
MAX_CHANGES = 4000
MAX_FILE = 64_000_000
# The longest text in a row. Only states of lessons and exercises are long.
TEXT = {"grammar_lesson_session": 60_000, "drill_session": 60_000, "dialogue_sessions": 4000, "reading_preferences": 4000,
        "reading_notes": 1500, "grammar_lesson_attempts": 1500, "grammar_diary": 1500, "sets": 48}


UNREADABLE = "Не удалось прочитать данные с телефона."


class SyncError(ValueError):
    """The phone sent something that this server can't read."""


class Outdated(SyncError):
    """This server can't take the changes now. The phone keeps them and tries again later."""


def _pack(value):
    return json.dumps(value, ensure_ascii=False, separators=(",", ":"))


def install(db):
    db.executescript("""
        create table if not exists app_state(key text primary key, value text not null);
        create table if not exists app_log(
            seq integer primary key autoincrement, tbl text not null, key text not null, at integer not null);
        create table if not exists app_cards(
            kind integer not null, id integer not null, mark integer not null, seq integer not null,
            primary key(kind, id)) without rowid;
        create table if not exists app_reviews(id integer primary key, seq integer not null, gone integer not null);
    """)
    # An added table or column gets its trigger again, because the old one is dropped first.
    signature = str(crc32(_pack(TABLES).encode()))
    row = db.execute("select value from app_state where key='triggers'").fetchone()
    present = {name for name, in db.execute("select name from sqlite_master where type='table'")} & TABLES.keys()
    signature += ":" + str(len(present))
    if row and row[0] == signature:
        return
    script = []
    for table in present:
        keys, _ = TABLES[table]
        for event, side in (("insert", "new"), ("update", "new"), ("delete", "old")):
            key = ",".join(f"{side}.{column}" for column in keys)
            script.append(f"""drop trigger if exists app_{table}_{event};
                create trigger app_{table}_{event} after {event} on {table} begin
                    insert into app_log(tbl,key,at) values('{table}',json_array({key}),
                        cast((julianday('now')-2440587.5)*86400000 as integer));
                end;""")
    db.executescript("begin;" + "".join(script) + "commit;")
    with db:
        db.execute("insert or replace into app_state values('triggers',?)", (signature,))
        db.execute("insert or ignore into app_state values('epoch',?)", (secrets.token_hex(8),))


def _number(value, low=-2**53, high=2**53):
    if type(value) is not int or not low <= value <= high:
        raise SyncError(UNREADABLE)
    return value


def _real(value, low, high):
    if type(value) not in (int, float) or not math.isfinite(value) or not low <= value <= high:
        raise SyncError(UNREADABLE)
    return float(value)


def _progress(state):
    """How far a lesson has got. A finished one is always further than a started one."""
    if state.get("passed"):
        return 1, state.get("last") or "", state.get("reviews") or 0
    return 0, "", (state.get("index") or 0) + (state.get("result") is not None)


def _join(table, ours, theirs, later):
    """Both sides worked on one lesson, test or dialogue. Returns the row that stays.

    `later` tells that the phone's change is the later one."""
    if table == "dialogue_sessions":
        far = [(bool(row[2]), len(json.loads(row[1]))) for row in (ours, theirs)]
        return theirs if far[1] > far[0] or far[1] == far[0] and later else ours
    mine, other = json.loads(ours[1]), json.loads(theirs[1])
    if "rounds" in mine and "rounds" in other:
        # A test may be passed again and again. The best result stays.
        row, state = (theirs, other) if later else (ours, mine)
        best = max((x["best"] for x in (mine, other) if x.get("best") is not None), default=None)
        rounds = max(mine["rounds"], other["rounds"])
        if (state.get("best"), state["rounds"]) == (best, rounds):
            return row
        return [row[0], json.dumps(state | {"best": best, "rounds": rounds}, ensure_ascii=False)]
    far = _progress(mine), _progress(other)
    return theirs if far[1] > far[0] or far[1] == far[0] and later else ours


class Exchange:
    def __init__(self, profile):
        self.profile, self.library = profile, profile.library
        self.col, self.db = profile.col, profile.library.db
        self.texts = None, {}
        # Opening a section creates its tables.
        profile.drills, profile.dialogues, profile.reading
        activity.init(self.db)
        install(self.db)
        self.epoch = self.db.execute("select value from app_state where key='epoch'").fetchone()[0]

    def __call__(self, body, device):
        if not isinstance(body, dict):
            raise SyncError(UNREADABLE)
        since, visits = self._since(body.get("cursor") or {}, device)
        changes, batch, ids, back = body.get("changes") or [], body.get("batch"), {}, set()
        if changes:
            if (not isinstance(changes, list) or len(changes) > MAX_CHANGES
                    or not isinstance(batch, str) or not re.fullmatch(r"[0-9a-f]{8,32}", batch)):
                raise SyncError(UNREADABLE)
            # A lost answer makes the phone send the same batch again, maybe after a new sign-in. It must not count twice.
            done = next((x for x in map(json.loads, self._values("batch:%")) if x["id"] == batch), None)
            if done:
                ids, back = done["ids"], {(table, key) for table, key in done["back"]}
            else:
                shift = int(time.time() * 1000) - _number(body.get("now", 0), 0)
                ids, back = self._apply(changes, shift, since, f"batch:{device}", batch)
        self._compare()
        rows, seq = self._rows(since, back), self._last()
        # A server that came back from a backup doesn't know the mark of a later visit, so the phone takes everything again.
        mark = visits[-1][1] if visits and visits[-1][0] == seq else secrets.token_hex(6)
        if not visits or visits[-1] != [seq, mark]:
            with self.db:
                self._keep(f"visit:{device}", [*visits[-1:], [seq, mark]])
        sched = self.col.sched
        return {"epoch": self.epoch, "seq": seq, "mark": mark, "full": not since, "ids": ids, "rows": rows,
                "now": int(time.time() * 1000), "today": sched.today, "cutoff": sched.day_cutoff,
                "offset": time.localtime().tm_gmtoff // 60, "day": activity.today()}

    def _values(self, name):
        return [value for value, in self.db.execute("select value from app_state where key like ?", (name,))]

    def _keep(self, name, value):
        self.db.execute("insert or replace into app_state values(?,?)", (name, _pack(value)))

    def _since(self, cursor, device):
        """What the phone has seen, and its last visit. An unknown visit means that the phone needs everything."""
        if not isinstance(cursor, dict):
            raise SyncError(UNREADABLE)
        visits = next(map(json.loads, self._values(f"visit:{device}")), [])
        seen = [_number(cursor.get("seq", 0), 0), cursor.get("mark")]
        if cursor.get("epoch") != self.epoch or seen not in visits:
            return 0, []
        # The answer to the latest visit could get lost. Then the phone comes with the mark of the one before it.
        return seen[0], [seen]

    # What the phone did ----------------------------------------------------------

    def _apply(self, changes, shift, since, mark, batch):
        groups, back = {}, set()
        for change in changes:
            if (not isinstance(change, dict) or not isinstance(change.get("k"), list) or not isinstance(change.get("t"), str)
                    or type(change.get("v")) not in (list, type(None)) or type(change.get("b")) not in (list, type(None))):
                raise SyncError(UNREADABLE)
            _number(change.get("at", 0)), _number(change.get("s") or 0)
            groups.setdefault(change["t"], []).append(change)
        if groups.keys() - TABLES.keys() - {"cards", "reviews", "deck", "pace", "selection", "added"}:
            raise Outdated("Сервер ещё не обновился под эту версию приложения.")
        size = self.db.execute("select page_count*page_size from pragma_page_count(), pragma_page_size()").fetchone()[0]
        if size > MAX_FILE:
            raise Outdated("В профиле накопилось слишком много данных. Напиши автору.")
        try:
            ids = self._added(groups.get("added", ()))
            self._reviews(groups.get("reviews", ()), back)
            self._cards(groups.get("cards", ()), shift, back)
            # A set goes before its words.
            order = [name for name in TABLES if name in groups]
            with self.db:
                for table in order:
                    for change in groups[table]:
                        # The phone learned about changes here up to this number before it changed the row.
                        self._row(table, change, shift, min(since, change["s"]) if since and change.get("s") else 0, back)
                self._keep(mark, {"id": batch, "ids": ids, "back": sorted(back)})
            self._settings(groups, shift, back)
        except (sqlite3.IntegrityError, sqlite3.InterfaceError, sqlite3.ProgrammingError, OverflowError,
                TypeError, KeyError, IndexError, AttributeError):
            raise SyncError(UNREADABLE) from None
        self.profile.reading.selection.cache = None
        self.profile._change()
        return ids, back

    def _settings(self, groups, shift, back):
        # The profile keeps sets, choices and known words in memory.
        library = self.library
        row = self.db.execute("select value from preferences where key='study_chosen'").fetchone()
        library.needs_choice = not (row and row[0])
        library.rebuild()
        marked = {}
        for cid in self.col.db.list("select id from cards where type=0 and queue=-1 and reps=0"):
            if cid in library.entries:
                stamp = json.loads(self.col.get_card(cid).custom_data or "{}").get(KNOWN_STAMP)
                if type(stamp) is int and stamp > 0:
                    marked[cid] = stamp
        library.known = dict(sorted(marked.items(), key=lambda item: item[1]))
        active, times = library.active, {}
        for change in groups.get("selection", ()):
            key, at = change["v"][0], change.get("at", 0) + shift
            # A choice made here after the phone's one stays.
            if library.chosen("selection") <= at and key in library.groups and library.groups[key][2]:
                active, times["selection"] = key, at
            else:
                back.add(("selection", "[]"))
        library._select(active if active in library.groups and library.groups[active][2] else ALL)
        for change in groups.get("pace", ()):
            at = change.get("at", 0) + shift
            try:
                if library.chosen("pace") > at:
                    raise ValueError
                self.profile.pace.set(*change["v"])
                times["pace"] = at
            except ValueError:
                back.add(("pace", "[]"))
        for name, at in times.items():
            library.chose(name, at)
        for change in groups.get("deck", ()):
            self._deck(change)

    def _row(self, table, change, shift, since, back):
        keys, columns = TABLES[table]
        key, value = change["k"], change.get("v")
        if len(key) != len(keys) or any(type(x) not in (int, str) or type(x) is str and len(x) > 80 for x in key):
            raise SyncError(UNREADABLE)
        name, where = _pack(key), " and ".join(f"{column}=?" for column in keys)
        if table == "activity":
            base, value = change.get("b") or [0, 0], value or [0, 0]
            more, right = _number(value[0]) - _number(base[0]), _number(value[1]) - _number(base[1])
            self.db.execute("""insert into activity values(?,?,?,?,?) on conflict(day,area,item) do update set
                attempts=max(0,attempts+?), correct=max(0,correct+?)""", (*key, max(0, more), max(0, right), more, right))
            return
        if value is not None and (len(value) != len(columns) or any(
                type(x) not in (int, str, float, type(None)) or type(x) is str and len(x) > TEXT.get(table, 400) for x in value)):
            raise SyncError(UNREADABLE)
        at, sent = change.get("at", 0) + shift, value
        # Both sides could have changed the row since they last met.
        ours = self.db.execute("select max(at) from app_log where tbl=? and key=? and seq>?", (table, name, since)).fetchone()[0]
        here = self._read(table, key) if ours and value is not None else None
        if here and table == "grammar_lesson_attempts" and key[1] == 0 and change.get("b") is None and here[0] != value[0]:
            # Tests number their answers on each device, so answers to different tasks can have one number. Both stay.
            back.add((table, name))
            last, = self.db.execute("select max(position) from grammar_lesson_attempts where lesson=? and run=0", key[:1]).fetchone()
            key = [*key[:2], last + 1]
        elif here and table in ("grammar_lesson_session", "dialogue_sessions"):
            try:
                value = _join(table, here, value, at >= ours)
            except (ValueError, TypeError, KeyError):
                raise SyncError(UNREADABLE) from None
            if value is here:
                back.add((table, name))
                return
        elif ours and ours > at:
            back.add((table, name))
            return
        if value is None:
            self._write(at, f"delete from {table} where {where}", key)
            return
        if table == "items" and (key[1] not in self.library.entries
                                 or not self.db.execute("select 1 from sets where id=?", key[:1]).fetchone()):
            back.add((table, name))
            return
        if table in ("drill_errors", "drill_words") and key[-1] not in self.library.entries:
            back.add((table, name))
            return
        if table == "sets":
            others = [normal(title) for ident, title in self.db.execute("select id,name from sets") if ident != key[0]]
            if len(others) >= 200:
                back.add((table, name))
                return
            if normal(value[0]) in others:
                value = [value[0][:44] + " (2)"]
        names = (*keys, *columns)
        updates = ",".join(f"{column}=excluded.{column}" for column in columns)
        self._write(at, f"""insert into {table}({','.join(names)}) values({','.join('?' * len(names))})
            on conflict({','.join(keys)}) do {'update set ' + updates if updates else 'nothing'}""", (*key, *value))
        if value != sent:
            back.add((table, name))

    def _read(self, table, key):
        keys, columns = TABLES[table]
        row = self.db.execute(f"select {','.join(columns)} from {table} where {' and '.join(f'{x}=?' for x in keys)}", key).fetchone()
        return list(row) if row else None

    def _write(self, at, sql, values):
        """The log keeps the time when the learner made the change, not when it arrived."""
        before = self._last()
        self.db.execute(sql, values)
        if self._last() > before:
            self.db.execute("update app_log set at=min(at,?) where seq>?", (at, before))

    def _added(self, changes):
        """Cards that the learner made on the phone get their real numbers here, 0 if a card can't be kept."""
        ids, new = {}, {}
        for change in changes:
            ident, (sentence, word, answer) = change["k"][0], (str(part) for part in change["v"])
            _number(ident, high=-1)
            found = self.col.db.scalar("select c.id from cards c join notes n on n.id=c.nid where n.sfld=? limit 1", sentence)
            if found is None and self.library.unique:
                found = self.library.first.get(normal(word)) or new.get(normal(word))
            if found is None:
                try:
                    if len(sentence) > 300 or len(word) > 100 or len(answer) > 2000:
                        raise ValueError
                    found = new[normal(word)] = self.profile.write(sentence, word, answer)
                except ValueError:
                    found = 0
            ids[str(ident)] = found
        if new:
            # The deck is read again once for all of them, because it takes a noticeable time.
            self.library.refresh()
        return ids

    def _reviews(self, changes, back):
        undone = {ident for ident, in self.db.execute("select id from app_reviews where gone=1")} if changes else ()
        for change in changes:
            ident, value = _number(change["k"][0], 1), change.get("v")
            if value is None:
                self.col.db.execute("delete from revlog where id=?", ident)
            elif ident in undone:
                back.add(("reviews", _pack([ident])))
            elif len(value) == len(LOG) and value[0] in self.library.entries:
                numbers = [_number(x, -2**31, 2**31) if i else _number(x) for i, x in enumerate(value)]
                self.col.db.execute("insert or ignore into revlog(id,cid,usn,ease,ivl,lastIvl,factor,time,type) "
                                    "values(?,?,-1,?,?,?,?,?,?)", ident, *numbers)

    def _cards(self, changes, shift, back):
        cards = []
        for change in changes:
            cid, value = change["k"][0], change["v"]
            if cid not in self.library.entries:
                continue
            if value is None or len(value) != len(CARD):
                raise SyncError(UNREADABLE)
            row = dict(zip(CARD, value))
            try:
                data = json.loads(row.pop("data") or "{}")
                own = json.loads(data.get("cd") or "{}")
            except ValueError:
                raise SyncError(UNREADABLE) from None
            card = self.col.get_card(cid)
            # The last answer decides, as in Anki's own exchange between devices. Both answers stay in the log.
            stamp = json.loads(card.custom_data or "{}").get(KNOWN_STAMP)
            here = max((card.last_review_time or 0) * 1000, stamp if type(stamp) is int else 0)
            if card.odid or here > change.get("at", 0) + shift:
                back.add(("cards", _pack([cid])))
                continue
            for name, number in row.items():
                setattr(card, name, _number(number, -2**31, 2**31 - 1))
            card.memory_state = cards_pb2.FsrsMemoryState(
                stability=_real(data["s"], 0, 1e6), difficulty=_real(data["d"], 0, 100)) if "s" in data and "d" in data else None
            card.desired_retention = _real(data["dr"], 0, 1) if "dr" in data else None
            card.decay = _real(data["decay"], 0, 10) if "decay" in data else None
            card.last_review_time = _number(data["lrt"], 0) if "lrt" in data else None
            card.original_position = _number(data["pos"], 0, 2**31 - 1) if "pos" in data else None
            if not isinstance(own, dict) or len(data.get("cd") or "") > 100:
                raise SyncError(UNREADABLE)
            card.custom_data = data.get("cd") or ""
            cards.append(card)
        if cards:
            self.col.update_cards(cards)

    def _deck(self, change):
        """Cards studied today count towards the same daily limit wherever they were answered."""
        place, value, base = change["k"][0], change["v"], change.get("b") or [[0, 0], [0, 0], None]
        deck = self.col.decks.get({"home": self.library.home}.get(place, self.col.decks.selected()))
        today = self.col.sched.today
        for field, now, before in (("newToday", value[0], base[0]), ("revToday", value[1], base[1])):
            if _number(now[0]) == today:
                more = _number(now[1], -10**6, 10**6) - (_number(before[1], -10**6, 10**6) if before[0] == today else 0)
                used = deck[field][1] if deck[field][0] == today else 0
                deck[field] = [today, max(0, used + more)]
        if value[2] != base[2]:
            limit = value[2]
            deck["newLimitToday"] = limit and {"today": _number(limit["today"], 0, 10**6), "limit": _number(limit["limit"], 0, 9999)}
        self.col.decks.update_dict(deck)

    # What the phone doesn't have yet -----------------------------------------------

    def _last(self):
        row = self.db.execute("select seq from sqlite_sequence where name='app_log'").fetchone()
        return row[0] if row else 0

    def _next(self):
        return self.db.execute("insert into app_log(tbl,key,at) values('','',0)").lastrowid

    def _compare(self):
        """Notice the cards, texts and reviews that changed since the last exchange with any phone."""
        library = self.library
        fresh = {(0, row[0]): crc32(repr(row[1:]).encode()) for row in
                 self.col.db.all(f"select id,{','.join(CARD)} from cards") if row[0] in library.entries}
        # Texts change rarely, so they are read again only after a change of the deck.
        state = (library.revision, *self.col.db.first("select count(),sum(mod),max(id) from notes"))
        if self.texts[0] != state:
            firsts, marks = set(library.first.values()), {}
            for cid, fields in self.col.db.all("select c.id,n.flds from cards c join notes n on n.id=c.nid"):
                if cid in library.entries:
                    extra = (library.answer_examples(cid), library.entries[cid].icon, cid in firsts)
                    marks[1, cid] = crc32((fields + repr(extra)).encode())
            self.texts = state, marks
        fresh |= self.texts[1]
        for key, value in self._single().items():
            fresh[2, key] = crc32(_pack(value).encode())
        stored = {(kind, ident): mark for kind, ident, mark in self.db.execute("select kind,id,mark from app_cards")}
        changed = [(key, mark) for key, mark in fresh.items() if stored.get(key) != mark]
        gone = [key for key in stored.keys() - fresh.keys() if stored[key] != -1]
        reviews = set(self.col.db.list("select id from revlog where ease between 1 and 4"))
        known = dict(self.db.execute("select id,gone from app_reviews"))
        new = [ident for ident in reviews if known.get(ident, 1)]
        undone = [ident for ident, lost in known.items() if not lost and ident not in reviews]
        with self.db:
            if changed or gone or new or undone:
                seq = self._next()
                self.db.executemany("insert or replace into app_cards values(?,?,?,?)",
                                    [(*key, mark, seq) for key, mark in changed] + [(*key, -1, seq) for key in gone])
                self.db.executemany("insert or replace into app_reviews values(?,?,?)",
                                    [(ident, seq, 0) for ident in new] + [(ident, seq, 1) for ident in undone])
            self.db.execute("""delete from app_log where tbl='' or seq not in (
                select max(seq) from app_log where tbl<>'' group by tbl,key)""")

    SINGLE = {1: "deck_home", 2: "deck_focus", 3: "pace", 4: "selection", 5: "groups", 6: "about"}

    def _single(self):
        """Whole values that are small or change rarely."""
        library, pace = self.library, self.profile.pace
        conf = pace.config()
        params = [round(x, 6) for x in (conf.get("fsrsParams6") or ())]
        decks = [self.col.decks.get(did) for did in (library.home, self.col.decks.selected())]
        limits = [[list(deck["newToday"]), list(deck["revToday"]), deck.get("newLimitToday") or None] for deck in decks]
        own = [key for key in library.groups if re.fullmatch("p[0-9]+", key)]
        return {
            1: limits[0], 2: limits[1],
            3: dict(mode=pace.mode, auto=pace.auto, number=conf["new"]["perDay"], params=params,
                    retention=round(conf["desiredRetention"], 4), steps=conf["new"]["delays"],
                    relearnSteps=conf["lapse"]["delays"], maximum=conf["rev"]["maxIvl"],
                    leech=conf["lapse"]["leechFails"], maxTaken=conf["maxTaken"], since=conf.get("ignoreRevlogsBeforeDate") or "",
                    last=pace.last, outcome=pace.outcome, failed=pace.failed, measured=pace.measured),
            4: [library.active],
            5: [[key, name, icon, SECTIONS.get(key, "mine"), sorted(ids)]
                for key, (name, icon, ids) in library.groups.items() if key not in own],
            6: dict(former=sorted(self.profile.grammar.former()), headings=len(library.first), unique=library.unique,
                    variants=sorted(library.archived.items())),
        }

    def _text(self, cid, dialogs, firsts):
        from .cards import safe_text
        entry, note = self.library.entries[cid], self.col.get_card(cid).note()
        return [entry.word, entry.front, entry.short, entry.index, entry.icon,
                WORD_LEVEL.get(normal(entry.word)), int(cid in firsts), dialogs.get(cid),
                safe_text(note["Front"]), safe_text(note["Back"]) + self.library.answer_examples(cid)]

    def _rows(self, since, back=()):
        rows, db = [], self.db
        if since:
            keys = {}
            for table, key in db.execute("select tbl,key from app_log where seq>? and tbl<>'' order by seq", (since,)):
                keys.setdefault(table, []).append(json.loads(key))
            for table, key in back:
                if table in TABLES and json.loads(key) not in keys.setdefault(table, []):
                    keys[table].append(json.loads(key))
        else:
            keys = {table: None for table in TABLES}
        for table, wanted in keys.items():
            names, columns = TABLES[table]
            fields = ",".join((*names, *columns))
            if wanted is None:
                rows += [[table, list(row[:len(names)]), list(row[len(names):])] for row in db.execute(f"select {fields} from {table}")]
                continue
            where = " and ".join(f"{column}=?" for column in names)
            for key in wanted:
                row = db.execute(f"select {fields} from {table} where {where}", key).fetchone()
                rows.append([table, key, list(row[len(names):]) if row else None])
        dialogs = {cid: ident for ident, cid in self.library.dialogs.items()}
        firsts = set(self.library.first.values())
        single = self._single()
        states = {row[0]: list(row[1:]) for row in self.col.db.all(f"select id,{','.join(CARD)} from cards")}
        # What the phone changed too late goes back to it as it is here.
        names = {name: ident for ident, name in self.SINGLE.items()}
        wanted = {(2, names[table]) if table in names else (0, json.loads(key)[0])
                  for table, key in back if table not in TABLES and table != "reviews"}
        rows += [["reviews", json.loads(key), None] for table, key in back if table == "reviews"]
        for kind, ident, mark, seq in db.execute("select kind,id,mark,seq from app_cards order by kind desc,id"):
            if seq <= since and (kind, ident) not in wanted:
                continue
            if kind == 2:
                rows.append([self.SINGLE[ident], [], single[ident]])
            elif mark == -1 and since:
                rows.append([("cards", "texts")[kind], [ident], None])
            elif mark != -1:
                rows.append(["texts", [ident], self._text(ident, dialogs, firsts)] if kind else ["cards", [ident], states[ident]])
        gone = [ident for ident, in db.execute("select id from app_reviews where seq>? and gone=1", (since,))]
        if since:
            rows += [["reviews", [ident], None] for ident in gone]
        fresh = {ident for ident, in db.execute("select id from app_reviews where seq>? and gone=0", (since,))}
        rows += [["reviews", [row[0]], list(row[1:])] for row in
                 self.col.db.all(f"select id,{','.join(LOG)} from revlog where ease between 1 and 4 order by id") if row[0] in fresh]
        return rows
