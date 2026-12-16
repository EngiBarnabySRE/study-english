"""Private, bilateral sharing of seven-day totals. Called on the profiles worker."""
from contextlib import closing
from datetime import date, datetime, time as boundary, timedelta
import hashlib
from pathlib import Path
import re
import secrets
import sqlite3
import time

from .activity import today


LIFETIME = 24 * 60 * 60
ALPHABET = "23456789ABCDEFGHJKLMNPQRSTUVWXYZ"
INVALID = "Код недействителен или уже использован. Попроси новый код."
STALE = "Запрос больше не действует. Обнови список друзей."


def _read(folder, name):
    return sqlite3.connect((folder / name).resolve().as_uri() + "?mode=ro", uri=True, timeout=0.2)


def weekly(folder: Path, day: str, loaded=None):
    """Read aggregates only, including the current study day from 04:00 server time."""
    last = date.fromisoformat(day)
    first = last - timedelta(days=6)
    start = int(datetime.combine(first, boundary(4)).timestamp()) * 1000
    end = int(datetime.combine(last + timedelta(days=1), boundary(4)).timestamp()) * 1000
    active = set()
    cards = reading = tasks = 0
    try:
        if folder.is_dir():
            query = """select date(id/1000,'unixepoch','localtime','-4 hours'), count(*)
                       from revlog where id>=? and id<? and ease between 1 and 4 group by 1"""
            # Anki uses exclusive locking. Only the owning worker can read a live collection.
            if loaded is not None:
                rows = loaded.col.db.all(query, start, end)
            else:
                with closing(_read(folder, "collection.anki2")) as col:
                    rows = col.execute(query, (start, end)).fetchall()
            for stamp, count in rows:
                cards += count
                active.add(stamp)
            with closing(_read(folder, "sets.sqlite")) as db:
                if db.execute("select 1 from sqlite_master where type='table' and name='activity'").fetchone():
                    for stamp, area, count in db.execute("""
                        select day,area,sum(attempts) from activity
                        where day between ? and ? and attempts>0
                            and area in ('reading','grammar','drills','dialogues')
                        group by day,area
                    """, (first.isoformat(), day)):
                        active.add(stamp)
                        if area == "reading":
                            reading += count
                        else:
                            tasks += count
    except (sqlite3.Error, OSError):
        # A missing or busy database must not prevent anyone from revoking access.
        return None
    return {"days": len(active), "cards": cards, "reading": reading, "tasks": tasks}


def _digest(code):
    if not isinstance(code, str):
        raise ValueError(INVALID)
    clean = code.strip().replace("-", "").replace(" ", "").upper()
    if len(clean) != 16 or any(c not in ALPHABET for c in clean):
        raise ValueError(INVALID)
    return hashlib.sha256(clean.encode("ascii")).hexdigest()


def _alias(value):
    if not isinstance(value, str):
        raise ValueError("Выбери псевдоним.")
    name = " ".join(value.split())
    if (not 2 <= len(name) <= 24 or not re.fullmatch(r"[а-яА-ЯёЁa-zA-Z0-9 _-]+", name)
            or not any(c.isalpha() for c in name) or sum(c.isdigit() for c in name) > 4):
        raise ValueError("Введи от 2 до 24 символов. Подойдут русские и английские буквы, "
                         "пробел, дефис, подчёркивание и до четырёх цифр.")
    return name


_FIELDS = {
    "alias": {"alias"}, "issue": set(), "revoke": {"ref"}, "preview": {"code"},
    "request": {"code", "owner", "consent"}, "approve": {"ref", "consent"},
    "remove": {"ref"}, "disable": set(),
}


class Friends:
    def __init__(self, root, demo=False, opened=None):
        self.file = root / ("friends-demo.sqlite" if demo else "friends.sqlite")
        self.profiles = root / ("demo" if demo else "profiles")
        self.opened = opened if opened is not None else {}

    def __call__(self, uid, payload=None):
        action = None
        if payload is not None:
            action = payload.get("action") if isinstance(payload, dict) else None
            if (not isinstance(action, str) or action not in _FIELDS
                    or set(payload) != {"action", *_FIELDS[action]}):
                raise ValueError("Проверь параметры запроса.")
            if "consent" in payload and payload["consent"] is not True:
                raise ValueError("Сначала подтверди обмен результатами.")
            if "ref" in payload and not isinstance(payload["ref"], str):
                raise ValueError(STALE)
        now = int(time.time())
        with closing(sqlite3.connect(self.file)) as db:
            db.executescript("""
                create table if not exists aliases(uid integer primary key, name text not null);
                create table if not exists invitations(
                    owner integer primary key, ref text unique, digest text unique, expires integer not null);
                create table if not exists connections(
                    ref text primary key, owner integer not null, guest integer not null,
                    expires integer, check(owner<>guest));
                create unique index if not exists friends_pair
                    on connections(min(owner,guest),max(owner,guest));
                create index if not exists friends_owner on connections(owner);
                create index if not exists friends_guest on connections(guest);
                create table if not exists lookups(uid integer primary key, until integer, attempts integer);
            """)
            with db:
                db.execute("delete from invitations where expires<=?", (now,))
                db.execute("delete from connections where expires<=?", (now,))
                db.execute("delete from lookups where until<=?", (now,))
                if action in ("preview", "request"):
                    db.execute("""insert into lookups values(?,?,1)
                        on conflict(uid) do update set attempts=attempts+1""", (uid, now+60))
            with db:
                # Code consumption and insertion of the pending pair must be atomic.
                db.execute("begin immediate")
                extra = self._change(db, uid, action, payload, now) if action else {}
                return {**self._snapshot(db, uid), **extra}

    def _change(self, db, uid, action, payload, now):
        if action == "disable":
            db.execute("delete from invitations where owner=?", (uid,))
            db.execute("delete from connections where owner=? or guest=?", (uid, uid))
            db.execute("delete from aliases where uid=?", (uid,))
            return {}
        if action == "alias":
            name = _alias(payload["alias"])
            pending = db.execute("""select 1 from connections
                where (owner=? or guest=?) and expires is not null""", (uid, uid)).fetchone()
            if pending or db.execute("select 1 from invitations where owner=?", (uid,)).fetchone():
                raise ValueError("Сначала заверши или отмени приглашения и запросы.")
            db.execute("insert or replace into aliases values(?,?)", (uid, name))
            return {}
        if not db.execute("select 1 from aliases where uid=?", (uid,)).fetchone():
            raise ValueError("Сначала выбери псевдоним.")
        if action == "issue":
            if db.execute("select 1 from invitations where owner=?", (uid,)).fetchone():
                raise ValueError("Сначала отмени действующий код.")
            code = "-".join("".join(secrets.choice(ALPHABET) for _ in range(4)) for _ in range(4))
            db.execute("insert into invitations values(?,?,?,?)",
                       (uid, secrets.token_hex(16), _digest(code), now+LIFETIME))
            return {"code": code}
        if action in ("preview", "request"):
            attempts = db.execute("select attempts from lookups where uid=?", (uid,)).fetchone()[0]
            if attempts > 20:
                raise ValueError("Слишком много проверок кода. Подожди минуту.")
            invite = db.execute("""select owner,name,expires from invitations join aliases on uid=owner
                where digest=? and owner<>? and expires>?""", (_digest(payload["code"]), uid, now)).fetchone()
            if not invite:
                raise ValueError(INVALID)
            owner, name, expires = invite
            if db.execute("""select 1 from connections where (owner=? and guest=?) or
                             (owner=? and guest=?)""", (owner, uid, uid, owner)).fetchone():
                raise ValueError("Вы уже друзья или запрос ждёт подтверждения.")
            if action == "preview":
                return {"preview": {"alias": name, "expires": expires}}
            if payload["owner"] != name:
                raise ValueError(INVALID)
            db.execute("delete from invitations where owner=?", (owner,))
            db.execute("insert into connections values(?,?,?,?)",
                       (secrets.token_hex(16), owner, uid, now+LIFETIME))
            return {}
        ref = payload["ref"]
        if action == "approve":
            changed = db.execute("""update connections set expires=null
                where ref=? and owner=? and expires>?""", (ref, uid, now))
        elif action == "revoke":
            changed = db.execute("delete from invitations where ref=? and owner=?", (ref, uid))
        else:
            changed = db.execute("delete from connections where ref=? and (owner=? or guest=?)", (ref, uid, uid))
        if not changed.rowcount:
            raise ValueError(STALE)
        return {}

    def _snapshot(self, db, uid):
        day = today()
        name = db.execute("select name from aliases where uid=?", (uid,)).fetchone()
        invitation = db.execute("select ref, expires from invitations where owner=?", (uid,)).fetchone()
        data = {
            "alias": name[0] if name else None, "day": day,
            "self": weekly(self.profiles / str(uid) / "vocabulary", day, self.opened.get(uid)),
            "invite": {"ref": invitation[0], "expires": invitation[1]} if invitation else None,
            "friends": [], "incoming": [], "outgoing": [],
        }
        rows = db.execute("""select ref, owner, guest, expires, name from connections
            join aliases on uid = case when owner=? then guest else owner end
            where owner=? or guest=? order by name,ref""", (uid, uid, uid))
        for ref, owner, guest, expires, alias in rows:
            item = {"ref": ref, "alias": alias}
            if expires is None:
                other = guest if uid == owner else owner
                item["week"] = weekly(self.profiles / str(other) / "vocabulary", day, self.opened.get(other))
                data["friends"].append(item)
            else:
                item["expires"] = expires
                data["incoming" if uid == owner else "outgoing"].append(item)
        return data
