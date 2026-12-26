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
MAX_WAITING = 300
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
                    name text not null, expires integer not null, uid integer);
                create table if not exists devices(
                    token text primary key, uid integer not null, name text not null,
                    created integer not null, seen integer not null);
                create index if not exists devices_owner on devices(uid);
            """)

    def _open(self):
        return closing(sqlite3.connect(self.file, timeout=5))

    def begin(self, name):
        name = " ".join(re.sub(r"[^\w .,()+-]", " ", str(name)).split())[:40] or "Android"
        code, secret, number, now = secrets.token_urlsafe(16), secrets.token_urlsafe(32), RNG.randint(10, 99), int(time.time())
        with self._open() as db, db:
            db.execute("delete from logins where expires<?", (now,))
            if db.execute("select count(*) from logins").fetchone()[0] >= MAX_WAITING:
                raise Busy("Сейчас слишком много входов. Попробуй через несколько минут.")
            db.execute("insert into logins values(?,?,?,?,?,null)", (_digest(code), _digest(secret), number, name, now + WAIT))
        return {"code": code, "secret": secret, "number": number, "expires": WAIT}

    def ask(self, code):
        """The name of the phone and three numbers for the buttons in the bot."""
        with self._open() as db:
            row = db.execute("select name,number from logins where code=? and expires>=? and uid is null",
                             (_digest(code), int(time.time()))).fetchone()
        if not row:
            raise Expired("Эта ссылка для входа устарела. Нажми «Войти» в приложении ещё раз.")
        numbers = RNG.sample([n for n in range(10, 100) if n != row[1]], 2) + [row[1]]
        RNG.shuffle(numbers)
        return row[0], numbers

    def confirm(self, code, uid, number):
        """One attempt. A wrong number cancels the sign-in."""
        with self._open() as db, db:
            row = db.execute("select name,number from logins where code=? and expires>=? and uid is null",
                             (_digest(code), int(time.time()))).fetchone()
            if not row:
                raise Expired("Эта ссылка для входа устарела. Нажми «Войти» в приложении ещё раз.")
            if number != row[1]:
                db.execute("delete from logins where code=?", (_digest(code),))
                return None
            db.execute("update logins set uid=? where code=?", (uid, _digest(code)))
            return row[0]

    def check(self, secret):
        """The app asks if the learner has confirmed. The token is given once and stored only as a digest."""
        now, key = int(time.time()), _digest(str(secret))
        with self._open() as db, db:
            row = db.execute("select uid,name from logins where secret=? and expires>=?", (key, now)).fetchone()
            if not row:
                raise Expired("Вход не подтверждён. Попробуй ещё раз.")
            if row[0] is None:
                return None, None
            token = secrets.token_urlsafe(32)
            db.execute("delete from logins where secret=?", (key,))
            db.execute("insert into devices values(?,?,?,?,?)", (_digest(token), row[0], row[1], now, now))
            db.execute("""delete from devices where uid=? and token not in (
                select token from devices where uid=? order by seen desc limit ?)""", (row[0], row[0], MAX_DEVICES))
        # The phone tells by the second value whether it is the same learner as before.
        return token, _digest(f"app:{row[0]}")[:16]

    def owner(self, token):
        """The learner and a short name of the phone for its own marks in the profile."""
        key, now = _digest(token), int(time.time())
        with self._open() as db, db:
            row = db.execute("select uid,seen from devices where token=?", (key,)).fetchone()
            if row and now - row[1] > 3600:
                db.execute("update devices set seen=? where token=?", (now, key))
        return (row[0], key[:12]) if row else None

    def names(self, uid):
        with self._open() as db:
            return [name for name, in db.execute("select name from devices where uid=? order by seen desc", (uid,))]

    def forget(self, uid, token=None):
        with self._open() as db, db:
            if token is None:
                return db.execute("delete from devices where uid=?", (uid,)).rowcount
            return db.execute("delete from devices where uid=? and token=?", (uid, _digest(token))).rowcount
