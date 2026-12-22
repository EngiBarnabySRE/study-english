"""Private totals, with separate bilateral permission for history beyond the week."""
from collections import defaultdict
from contextlib import closing, nullcontext
from datetime import date, datetime, time as boundary, timedelta
import hashlib
import logging
from pathlib import Path
import re
import secrets
import sqlite3
import time

from anki.errors import BackendError

from .activity import today
from .drill_tasks import BY_MEANING
from .progress import RATED, STUDY_DAY


LIFETIME = 24 * 60 * 60
ALPHABET = "23456789ABCDEFGHJKLMNPQRSTUVWXYZ"
INVALID = "Код недействителен или уже использован. Попроси новый код."
STALE = "Запрос больше не действует. Обнови список друзей."


def _read(folder, name):
    return sqlite3.connect((folder / name).resolve().as_uri() + "?mode=ro", uri=True, timeout=0.2)


def _totals(folder: Path, day: str, loaded=None, *, history=False):
    """One grouped read per source. Never query an unshared period for a peer."""
    last = date.fromisoformat(day)
    first = {str(n): (last - timedelta(days=n-1)).isoformat() if n else ""
             for n in ((7, 30, 90, 0) if history else (7,))}
    end = int(datetime.combine(last + timedelta(days=1), boundary(4)).timestamp()) * 1000
    active = defaultdict(lambda: [0, 0, 0, 0])
    try:
        if folder.is_dir():
            query = f"select {STUDY_DAY}, count(*) from revlog where {RATED}"
            params = (end,)
            if not history:
                query += " and id>=?"
                start = datetime.combine(date.fromisoformat(first["7"]), boundary(4))
                params += (int(start.timestamp()) * 1000,)
            query += " group by 1"
            # Anki uses exclusive locking. Only the owning worker can read a live collection.
            if loaded is not None:
                rows = loaded.col.db.all(query, *params)
            else:
                with closing(_read(folder, "collection.anki2")) as col:
                    rows = col.execute(query, params).fetchall()
            for stamp, count in rows:
                active[stamp][0] = count
            with (nullcontext(loaded.library.db) if loaded else closing(_read(folder, "sets.sqlite"))) as db:
                if db.execute("select 1 from sqlite_master where type='table' and name='activity'").fetchone():
                    for stamp, area, count, written in db.execute(f"""
                        select day,area,sum(attempts),
                            sum(case when area='drills' and item in {BY_MEANING} then correct else 0 end)
                        from activity
                        where day between ? and ?
                            and area in ('reading','grammar','drills','dialogues')
                        group by day,area having sum(attempts)>0
                    """, (min(first.values()), day)):
                        active[stamp][1 if area == "reading" else 2] += count
                        active[stamp][3] += written
    except (sqlite3.Error, OSError, BackendError):
        # A missing or busy database must not prevent anyone from revoking access.
        return dict.fromkeys(first)
    totals = {period: dict(days=0, cards=0, reading=0, tasks=0, written=0) for period in first}
    for stamp, (cards, reading, tasks, written) in active.items():
        for period, start_day in first.items():
            if stamp >= start_day:
                result = totals[period]
                result["days"] += 1
                result["cards"] += cards
                result["reading"] += reading
                result["tasks"] += tasks
                result["written"] += written
    return totals


def weekly(folder: Path, day: str, loaded=None):
    return _totals(folder, day, loaded)["7"]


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
    "history": {"ref", "consent"}, "remove": {"ref"}, "disable": set(),
}
_OPTIONAL = {"issue": {"alias"}, "request": {"alias", "history"}, "approve": {"history"}}


def _consent(db, ref, uid, enabled):
    if enabled:
        db.execute("insert or ignore into history_consent(ref,uid) values(?,?)", (ref, uid))
    else:
        db.execute("delete from history_consent where ref=? and uid=?", (ref, uid))


class Friends:
    def __init__(self, root, demo=False, opened=None, on_request=None):
        self.file = root / ("friends-demo.sqlite" if demo else "friends.sqlite")
        self.profiles = root / ("demo" if demo else "profiles")
        self.opened = opened if opened is not None else {}
        self.on_request = on_request

    def __call__(self, uid, payload=None):
        action = None
        if payload is not None:
            action = payload.get("action") if isinstance(payload, dict) else None
            if (not isinstance(action, str) or action not in _FIELDS
                    or set(payload) - _OPTIONAL.get(action, set()) != {"action", *_FIELDS[action]}
                    or type(payload.get("history", False)) is not bool
                    or type(payload.get("consent", False)) is not bool):
                raise ValueError("Проверь параметры запроса.")
            if action in ("request", "approve") and not payload["consent"]:
                raise ValueError("Сначала подтверди обмен результатами.")
            if "ref" in payload and not isinstance(payload["ref"], str):
                raise ValueError(STALE)
        now = int(time.time())
        with closing(sqlite3.connect(self.file)) as db:
            db.executescript("""
                pragma foreign_keys=on;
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
                create table if not exists history_consent(
                    ref text not null references connections(ref) on delete cascade,
                    uid integer not null, primary key(ref,uid));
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
                notice = extra.pop("_notice", None)
                result = {**self._snapshot(db, uid), **extra}
        # Only notify about a committed request, after releasing the SQLite lock.
        if notice and self.on_request is not None:
            try:
                self.on_request(*notice)
            except Exception as exc:
                logging.warning("Friend notification failed (%s)", type(exc).__name__)
        return result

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
        if action != "preview":
            current = db.execute("select name from aliases where uid=?", (uid,)).fetchone()
            if "alias" in payload:
                name = _alias(payload["alias"])
                if not current:
                    db.execute("insert into aliases values(?,?)", (uid, name))
                elif current[0] != name:
                    raise ValueError("Псевдоним уже изменился. Обнови список друзей.")
            elif not current:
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
            ref = secrets.token_hex(16)
            db.execute("insert into connections values(?,?,?,?)", (ref, owner, uid, now+LIFETIME))
            if payload.get("history"):
                _consent(db, ref, uid, True)
            return {"_notice": (owner, ref)}
        ref = payload["ref"]
        if action == "history":
            if not db.execute("""select 1 from connections where ref=? and expires is null
                and (owner=? or guest=?)""", (ref, uid, uid)).fetchone():
                raise ValueError(STALE)
            _consent(db, ref, uid, payload["consent"])
            return {}
        if action == "approve":
            changed = db.execute("""update connections set expires=null
                where ref=? and owner=? and expires>?""", (ref, uid, now))
        elif action == "revoke":
            changed = db.execute("delete from invitations where ref=? and owner=?", (ref, uid))
        else:
            changed = db.execute("delete from connections where ref=? and (owner=? or guest=?)", (ref, uid, uid))
        if not changed.rowcount:
            raise ValueError(STALE)
        if action == "approve" and payload.get("history"):
            _consent(db, ref, uid, True)
        return {}

    def _snapshot(self, db, uid):
        day = today()
        name = db.execute("select name from aliases where uid=?", (uid,)).fetchone()
        invitation = db.execute("select ref, expires from invitations where owner=?", (uid,)).fetchone()
        own = _totals(self.profiles / str(uid) / "vocabulary", day, self.opened.get(uid), history=True)
        data = {
            "alias": name[0] if name else None, "day": day,
            "self": own.pop("7"), "periods": own,
            "invite": {"ref": invitation[0], "expires": invitation[1]} if invitation else None,
            "friends": [], "incoming": [], "outgoing": [],
        }
        rows = db.execute("""select c.ref, owner, guest, expires, name,
                exists(select 1 from history_consent where ref=c.ref and uid=c.owner),
                exists(select 1 from history_consent where ref=c.ref and uid=c.guest)
            from connections c join aliases on uid = case when owner=? then guest else owner end
            where owner=? or guest=? order by name,ref""", (uid, uid, uid))
        for ref, owner, guest, expires, alias, a, b in rows:
            mine, theirs = (a, b) if uid == owner else (b, a)
            item = {"ref": ref, "alias": alias, "mine": bool(mine), "theirs": bool(theirs)}
            if expires is None:
                other = guest if uid == owner else owner
                totals = _totals(self.profiles / str(other) / "vocabulary", day,
                                 self.opened.get(other), history=bool(mine and theirs))
                item["week"] = totals.pop("7")
                if totals:
                    item["periods"] = totals
                data["friends"].append(item)
            else:
                item["expires"] = expires
                data["incoming" if uid == owner else "outgoing"].append(item)
        return data
