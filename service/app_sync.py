"""The Android app works without a network and keeps a copy of the learner's data.

One exchange does two things. First it applies what the learner did on the phone, then it sends back
every row that has changed here since the phone's last visit. Rows of sets.sqlite are followed by
triggers, cards and reviews by comparison with what the phones already have.
"""
import json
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


class SyncError(ValueError):
    """The phone sent something that this server can't read."""


class Outdated(SyncError):
    """The app is newer than this server."""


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
        raise SyncError("Не удалось прочитать данные с телефона.")
    return value


class Exchange:
    def __init__(self, profile):
        self.profile, self.library = profile, profile.library
        self.col, self.db = profile.col, profile.library.db
        # Opening a section creates its tables.
        profile.drills, profile.dialogues, profile.reading
        activity.init(self.db)
        install(self.db)
        self.epoch = self.db.execute("select value from app_state where key='epoch'").fetchone()[0]

    def __call__(self, body, device):
        if not isinstance(body, dict):
            raise SyncError("Не удалось прочитать данные с телефона.")
        cursor = body.get("cursor") or {}
        since = _number(cursor.get("seq", 0), 0) if cursor.get("epoch") == self.epoch else 0
        if since > self._last():
            since = 0  # The server came back from a backup. The phone takes everything again.
        changes, batch, ids = body.get("changes") or [], body.get("batch"), {}
        if changes:
            if not isinstance(changes, list) or len(changes) > MAX_CHANGES or not re.fullmatch(r"[0-9a-f]{8,32}", batch or ""):
                raise SyncError("Не удалось прочитать данные с телефона.")
            mark = f"batch:{device}"
            row = self.db.execute("select value from app_state where key=?", (mark,)).fetchone()
            done = json.loads(row[0]) if row else {}
            # A lost answer makes the phone send the same batch again. It must not count twice.
            if done.get("id") == batch:
                ids = done["ids"]
            else:
                shift = int(time.time() * 1000) - _number(body.get("now", 0), 0)
                ids = self._apply(changes, shift, since, mark, batch)
        self._compare()
        rows, seq = self._rows(since), self._last()
        sched = self.col.sched
        return {"epoch": self.epoch, "seq": seq, "full": not since, "ids": ids, "rows": rows,
                "now": int(time.time() * 1000), "today": sched.today, "cutoff": sched.day_cutoff,
                "offset": time.localtime().tm_gmtoff // 60, "day": activity.today()}

    # What the phone did ----------------------------------------------------------

    def _apply(self, changes, shift, since, mark, batch):
        groups = {}
        for change in changes:
            if not isinstance(change, dict) or not isinstance(change.get("k"), list):
                raise SyncError("Не удалось прочитать данные с телефона.")
            groups.setdefault(change.get("t"), []).append(change)
        if groups.keys() - TABLES.keys() - {"cards", "reviews", "deck", "pace", "selection", "added"}:
            raise Outdated("Сервер ещё не обновился под эту версию приложения.")
        ids = {}
        for change in groups.get("added", ()):
            ids[str(change["k"][0])] = self._add(change["v"])
        self._reviews(groups.get("reviews", ()))
        self._cards(groups.get("cards", ()), shift)
        # A set goes before its words.
        order = [name for name in TABLES if name in groups]
        try:
            with self.db:
                for table in order:
                    for change in groups[table]:
                        self._row(table, change, shift, since)
                self.db.execute("insert or replace into app_state values(?,?)", (mark, _pack({"id": batch, "ids": ids})))
        except (sqlite3.IntegrityError, sqlite3.InterfaceError, OverflowError):
            raise SyncError("Не удалось прочитать данные с телефона.") from None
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
        active = library.active
        for change in groups.get("selection", ()):
            if change["v"][0] in library.groups and library.groups[change["v"][0]][2]:
                active = change["v"][0]
        library._select(active if active in library.groups and library.groups[active][2] else ALL)
        for change in groups.get("pace", ()):
            mode, number, auto = change["v"]
            self.profile.pace.set(mode, number, auto)
        for change in groups.get("deck", ()):
            self._deck(change)
        self.profile.reading.selection.cache = None
        self.profile._change()
        return ids

    def _row(self, table, change, shift, since):
        keys, columns = TABLES[table]
        key, value = change["k"], change.get("v")
        if len(key) != len(keys) or any(type(x) not in (int, str) for x in key):
            raise SyncError("Не удалось прочитать данные с телефона.")
        where = " and ".join(f"{column}=?" for column in keys)
        if table == "activity":
            base, value = change.get("b") or [0, 0], value or [0, 0]
            more, right = _number(value[0]) - _number(base[0]), _number(value[1]) - _number(base[1])
            self.db.execute("""insert into activity values(?,?,?,?,?) on conflict(day,area,item) do update set
                attempts=max(0,attempts+?), correct=max(0,correct+?)""", (*key, max(0, more), max(0, right), more, right))
            return
        # Both sides could have changed the row since they last met. The later change stays.
        ours = self.db.execute("select max(at) from app_log where tbl=? and key=? and seq>?",
                               (table, _pack(key), since)).fetchone()[0]
        if ours and ours > _number(change.get("at", 0)) + shift:
            return
        if value is None:
            self.db.execute(f"delete from {table} where {where}", key)
            return
        if len(value) != len(columns) or any(type(x) not in (int, str, float, type(None)) for x in value):
            raise SyncError("Не удалось прочитать данные с телефона.")
        if table == "items" and (key[1] not in self.library.entries
                                 or not self.db.execute("select 1 from sets where id=?", key[:1]).fetchone()):
            return
        if table in ("drill_errors", "drill_words") and key[-1] not in self.library.entries:
            return
        if table == "sets" and any(normal(name) == normal(value[0]) for ident, name in
                                   self.db.execute("select id,name from sets") if ident != key[0]):
            value = [value[0][:44] + " (2)"]
        names = (*keys, *columns)
        updates = ",".join(f"{column}=excluded.{column}" for column in columns)
        self.db.execute(f"""insert into {table}({','.join(names)}) values({','.join('?' * len(names))})
            on conflict({','.join(keys)}) do {'update set ' + updates if updates else 'nothing'}""", (*key, *value))

    def _add(self, value):
        """A card that the learner made on the phone gets its real number here, 0 if it can't be kept."""
        sentence, word, answer = (str(part) for part in value)
        found = self.col.db.scalar("select c.id from cards c join notes n on n.id=c.nid where n.sfld=? limit 1", sentence)
        if found is None and self.library.unique:
            found = self.library.first.get(normal(word))
        if found is not None:
            return found
        try:
            return self.profile.create(sentence, word, answer)
        except ValueError:
            return 0

    def _reviews(self, changes):
        for change in changes:
            ident, value = _number(change["k"][0], 1), change.get("v")
            if value is None:
                self.col.db.execute("delete from revlog where id=?", ident)
            elif len(value) == len(LOG) and value[0] in self.library.entries:
                numbers = [_number(x) for x in value]
                self.col.db.execute("insert or ignore into revlog(id,cid,usn,ease,ivl,lastIvl,factor,time,type) "
                                    "values(?,?,-1,?,?,?,?,?,?)", ident, *numbers)

    def _cards(self, changes, shift):
        cards = []
        for change in changes:
            cid, value = change["k"][0], change["v"]
            if cid not in self.library.entries or len(value) != len(CARD):
                continue
            row = dict(zip(CARD, value))
            data = json.loads(row.pop("data") or "{}")
            card = self.col.get_card(cid)
            base = change.get("b")
            # The last answer decides, as in Anki's own exchange between devices. Both answers stay in the log.
            if base is not None and self._state(cid) != base and card.mod * 1000 > _number(change["at"]) + shift:
                continue
            if card.odid:
                continue
            for name, number in row.items():
                setattr(card, name, _number(number, -2**31, 2**31))
            card.memory_state = cards_pb2.FsrsMemoryState(
                stability=float(data["s"]), difficulty=float(data["d"])) if "s" in data and "d" in data else None
            card.desired_retention = float(data["dr"]) if "dr" in data else None
            card.decay = float(data["decay"]) if "decay" in data else None
            card.last_review_time = int(data["lrt"]) if "lrt" in data else None
            card.original_position = int(data["pos"]) if "pos" in data else None
            card.custom_data = data.get("cd", "")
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
                more = _number(now[1]) - (_number(before[1]) if before[0] == today else 0)
                used = deck[field][1] if deck[field][0] == today else 0
                deck[field] = [today, max(0, used + more)]
        if value[2] != base[2]:
            limit = value[2]
            deck["newLimitToday"] = limit and {"today": _number(limit["today"]), "limit": _number(limit["limit"], 0, 9999)}
        self.col.decks.update_dict(deck)

    # What the phone doesn't have yet -----------------------------------------------

    def _state(self, cid):
        row = self.col.db.first(f"select {','.join(CARD)} from cards where id=?", cid)
        return list(row) if row else None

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
        firsts = set(library.first.values())
        for cid, fields in self.col.db.all("select c.id,n.flds from cards c join notes n on n.id=c.nid"):
            if cid in library.entries:
                extra = (library.answer_examples(cid), library.entries[cid].icon, cid in firsts)
                fresh[1, cid] = crc32((fields + repr(extra)).encode())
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

    def _rows(self, since):
        rows, db = [], self.db
        if since:
            keys = {}
            for table, key in db.execute("select tbl,key from app_log where seq>? and tbl<>'' order by seq", (since,)):
                keys.setdefault(table, []).append(json.loads(key))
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
        for kind, ident, mark in db.execute("select kind,id,mark from app_cards where seq>? order by kind desc,id", (since,)):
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
