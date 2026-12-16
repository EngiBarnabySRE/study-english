"""A private, durable feedback inbox. The administrator is paired over SSH."""
from contextlib import closing
import hashlib
from pathlib import Path
import secrets
import sqlite3
import sys
import time


class TooSoon(ValueError):
    pass


class Feedback:
    def __init__(self, root):
        self.db = sqlite3.connect(root / "feedback.sqlite")
        self.db.executescript("""
            create table if not exists delivery (
                id integer primary key check (id=1), owner integer,
                digest text, expires integer
            );
            insert or ignore into delivery(id) values(1);
            create table if not exists feedback (
                id integer primary key, body text not null,
                created integer not null, sent integer
            );
            create table if not exists cooldown (uid integer primary key, until_ts integer);
            create index if not exists feedback_pending on feedback(id) where sent is null;
        """)

    def close(self):
        self.db.close()

    def owner(self):
        return self.db.execute("select owner from delivery where id=1").fetchone()[0]

    def issue(self):
        # Never make the first public user an administrator.
        key = "owner_" + secrets.token_urlsafe(24)
        with self.db:
            row = self.db.execute(
                "update delivery set digest=?, expires=? where id=1 and owner is null",
                (hashlib.sha256(key.encode()).hexdigest(), int(time.time())+1800),
            )
            return key if row.rowcount == 1 else None

    def activate(self, uid, key):
        if not key.startswith("owner_") or len(key) != 38:
            return False
        with self.db:
            return self.db.execute(
                "update delivery set owner=?,digest=null,expires=null "
                "where id=1 and owner is null and digest=? and expires>?",
                (uid, hashlib.sha256(key.encode()).hexdigest(), int(time.time())),
            ).rowcount == 1

    def add(self, uid, text):
        body = text.strip()
        if not 1 <= len(body) <= 1500 or any(ord(c)<32 and c not in "\n\r\t" for c in body):
            raise ValueError("Напиши от 1 до 1500 символов обычным текстом.")
        now = int(time.time())
        with self.db:
            self.db.execute("delete from cooldown where until_ts<=?", (now,))
            change = self.db.execute("insert or ignore into cooldown values(?,?)", (uid, now+60))
            if change.rowcount == 0:
                raise TooSoon("Предыдущий отзыв сохранён. Следующий можно отправить через минуту.")
            return self.db.execute(
                "insert into feedback(body,created) values(?,?)", (body, now)
            ).lastrowid

    def pending(self):
        return self.db.execute(
            "select id, body from feedback where sent is null order by id limit 1"
        ).fetchone()

    def delivered(self, ident):
        with self.db:
            self.db.execute("update feedback set sent=? where id=?", (int(time.time()), ident))

    def recent(self, uid):
        if self.owner() != uid:
            return []
        return self.db.execute("select id, body from feedback order by id desc limit 5").fetchall()


def issue():
    if not sys.stdout.isatty():
        raise SystemExit("Use a private interactive terminal.")
    with closing(Feedback(Path("/var/lib/study-english"))) as box:
        key = box.issue()
        print(key or "ALREADY_CONNECTED")


if __name__ == "__main__":
    issue()
