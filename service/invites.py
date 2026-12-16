"""Telegram members for open signup and optional private invitations."""
import hashlib
import secrets
import sqlite3
import time
from contextlib import contextmanager
from pathlib import Path


def digest(code):
    return hashlib.sha256(code.encode()).hexdigest()


class Invitations:
    def __init__(self, folder: Path):
        self.db = sqlite3.connect(folder / "reminders.sqlite", isolation_level=None)
        self.db.execute("create table if not exists paired(uid integer primary key)")
        self.db.execute("create table if not exists invites(digest text primary key, expires integer)")

    def close(self):
        self.db.close()

    @contextmanager
    def transaction(self):
        self.db.execute("begin immediate")
        try:
            yield
        except BaseException:
            self.db.rollback()
            raise
        else:
            self.db.commit()

    def allowed(self, uid):
        return self.db.execute("select 1 from paired where uid=?", (uid,)).fetchone() is not None

    def register(self, uid):
        self.db.execute("insert or ignore into paired values(?)", (uid,))

    def issue(self):
        with self.transaction():
            used = self.db.execute("select count(*) from paired").fetchone()[0]
            self.db.execute("delete from invites")
            codes = [secrets.token_urlsafe(24) for _ in range(2 - used)]
            now = int(time.time())
            self.db.executemany("insert into invites values(?,?)",
                                [(digest(code), now + 48 * 3600) for code in codes])
            return codes

    def accept(self, uid, code):
        if not code or len(code) != 32:
            return False
        with self.transaction():
            if self.allowed(uid) or self.db.execute("select count(*) from paired").fetchone()[0] >= 2:
                return False
            consumed = self.db.execute("delete from invites where digest=? and expires>?",
                                       (digest(code), int(time.time())))
            if consumed.rowcount != 1:
                return False
            self.db.execute("insert into paired values(?)", (uid,))
            return True
