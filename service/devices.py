"""Sign-in of the Android app through the bot, without a password.

The app shows a number and opens the bot. The learner picks the same number there, so a stranger
who sends somebody a link to the bot gets nothing: the number is only on the screen of the phone.
"""
from contextlib import closing
import hashlib
import random
import re
import secrets
import sqlite3
import time

WAIT = 10 * 60
MAX_WAITING, MAX_WAITING_HERE = 300, 20
MAX_DEVICES = 10
CODE = re.compile(r"[A-Za-z0-9_-]{22}")
RNG = random.SystemRandom()


class Expired(ValueError):
    pass


class Busy(ValueError):
    pass


def _digest(value):
    return hashlib.sha256(value.encode()).hexdigest()


class Devices:
    def __init__(self, root):
        self.file = root / "devices.sqlite"
        with self._open() as db, db:
            db.executescript("""
                create table if not exists logins(
                    code text primary key, secret text unique not null, number integer not null,
                    source text not null, expires integer not null);
                create table if not exists devices(
                    token text primary key, uid integer not null, created integer not null, seen integer not null);
                create index if not exists devices_owner on devices(uid);
            """)

    def _open(self):
        return closing(sqlite3.connect(self.file, timeout=5))

    def begin(self, address=""):
        """The secret stays on the phone and becomes its token once the learner has confirmed the number."""
        code, secret, number, now = secrets.token_urlsafe(16), secrets.token_urlsafe(32), RNG.randint(10, 99), int(time.time())
        source = _digest(address)
        with self._open() as db, db:
            db.execute("delete from logins where expires<?", (now,))
            waiting, here = db.execute("select count(*), coalesce(sum(source=?),0) from logins", (source,)).fetchone()
            if waiting >= MAX_WAITING or here >= MAX_WAITING_HERE:
                raise Busy("Сейчас слишком много входов. Попробуй через несколько минут.")
            db.execute("insert into logins values(?,?,?,?,?)", (_digest(code), _digest(secret), number, source, now + WAIT))
        return {"code": code, "secret": secret, "number": number, "expires": WAIT}

    @staticmethod
    def _waiting(db, code):
        row = db.execute("select number,secret from logins where code=? and expires>=?", (_digest(code), int(time.time()))).fetchone()
        if not row:
            raise Expired("Эта ссылка для входа устарела. Нажми «Войти» в приложении ещё раз.")
        return row

    def ask(self, code):
        """Six numbers for the buttons in the bot. One of them is on the screen of the phone."""
        with self._open() as db:
            number, _ = self._waiting(db, code)
        numbers = RNG.sample([n for n in range(10, 100) if n != number], 5) + [number]
        RNG.shuffle(numbers)
        return numbers

    def confirm(self, code, uid, number):
        """One attempt. A wrong number cancels the sign-in."""
        now = int(time.time())
        with self._open() as db, db:
            right, token = self._waiting(db, code)
            db.execute("delete from logins where code=?", (_digest(code),))
            if number != right:
                return False
            db.execute("insert into devices values(?,?,?,?)", (token, uid, now, now))
            db.execute("""delete from devices where uid=? and token not in (
                select token from devices where uid=? order by seen desc, created desc limit ?)""", (uid, uid, MAX_DEVICES))
        return True

    def check(self, secret):
        """The app asks if the learner has confirmed. It may ask again if the answer got lost."""
        key = _digest(secret)
        with self._open() as db:
            row = db.execute("select uid from devices where token=?", (key,)).fetchone()
            if row:
                # The phone tells by the second value whether it is the same learner as before.
                return secret, _digest(f"app:{row[0]}")[:16]
            if db.execute("select 1 from logins where secret=? and expires>=?", (key, int(time.time()))).fetchone():
                return None, None
        raise Expired("Вход не подтверждён. Попробуй ещё раз.")

    def owner(self, token):
        """The learner and a short name of the phone for its own marks in the profile."""
        key, now = _digest(token), int(time.time())
        with self._open() as db, db:
            row = db.execute("select uid,seen from devices where token=?", (key,)).fetchone()
            if row and now - row[1] > 3600:
                db.execute("update devices set seen=? where token=?", (now, key))
        return (row[0], key[:12]) if row else None

    def count(self, uid):
        with self._open() as db:
            return db.execute("select count(*) from devices where uid=?", (uid,)).fetchone()[0]

    def forget(self, uid, token=None):
        with self._open() as db, db:
            if token is None:
                return db.execute("delete from devices where uid=?", (uid,)).rowcount
            return db.execute("delete from devices where uid=? and token=?", (uid, _digest(token))).rowcount
