import asyncio
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from datetime import date, datetime, time, timedelta
import hashlib
import hmac
import json
from pathlib import Path
import sqlite3
import tempfile
import time as clock
import unittest
from unittest.mock import patch
from urllib.parse import urlencode

from fastapi.testclient import TestClient

from service.activity import record, today
from service.cards import Vocabulary
from service.friends import Friends, LIFETIME, weekly
from service.main import Settings, create


A, B, C = 1000000001, 1000000002, 1000000003


class FriendsTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.api = Friends(self.root)
        for uid, alias in [(A, "Север"), (B, "Юг"), (C, "Зенит")]:
            self.api(uid, {"action": "alias", "alias": alias})

    def request(self, owner=A, guest=B):
        invitation = self.api(owner, {"action": "issue"})
        sent = self.api(guest, {"action": "request", "code": invitation["code"],
                                "owner": invitation["alias"], "consent": True})
        return sent["outgoing"][-1]["ref"]

    def connect(self, owner=A, guest=B):
        ref = self.request(owner, guest)
        self.api(owner, {"action": "approve", "ref": ref, "consent": True})
        return ref

    def test_no_stats_before_approval_or_telegram_ids_in_results(self):
        self.assertIsNone(self.api(7)["alias"])
        self.assertFalse((self.root / "profiles").exists())
        with self.assertRaises(ValueError):
            self.api(7, {"action": "issue"})
        issue = self.api(A, {"action": "issue"})
        code = issue["code"]
        self.assertNotIn("code", self.api(A))
        with closing(sqlite3.connect(self.api.file)) as db:
            stored = db.execute("select digest from invitations").fetchone()[0]
            self.assertNotIn(code.replace("-", ""), stored)
        preview = self.api(B, {"action": "preview", "code": code.lower().replace("-", " ")})
        self.assertEqual(set(preview["preview"]), {"alias", "expires"})
        self.assertEqual(preview["preview"]["alias"], "Север")
        self.assertFalse(preview["friends"] or self.api(A)["incoming"])
        request = {"action": "request", "code": code, "owner": "Север", "consent": True}
        for uid, invalid in [(A, request), (B, {**request, "consent": 1}),
                             (B, {**request, "owner": "Другой"}), (B, {**request, "uid": A})]:
            with self.assertRaises(ValueError):
                self.api(uid, invalid)
        with patch("service.friends.weekly", wraps=weekly) as totals:
            pending = self.api(B, request)
            self.assertEqual(totals.call_count, 1)
            self.assertEqual(totals.call_args.args[0].parent.name, str(B))
        self.assertFalse(pending["friends"])
        self.assertEqual(set(pending["outgoing"][0]), {"ref", "alias", "expires"})
        ref = pending["outgoing"][0]["ref"]
        self.assertEqual(self.api(A)["incoming"][0]["ref"], ref)
        self.assertIsNone(self.api(A)["invite"])
        self.assertNotIn(code, json.dumps(pending))
        approve = {"action": "approve", "ref": ref, "consent": True}
        for uid, invalid in [(C, request), (C, approve), (B, approve), (A, {**approve, "consent": False}),
                             (B, {"action": "alias", "alias": "Новый"})]:
            with self.assertRaises(ValueError):
                self.api(uid, invalid)
        result = self.api(A, approve)
        peer, = result["friends"]
        self.assertEqual(set(peer), {"ref", "alias", "week"})
        self.assertEqual(peer["alias"], "Юг")
        self.assertEqual(set(peer["week"]), {"days", "cards", "reading", "tasks"})
        for uid in (A, B, C):
            self.assertNotIn(str(uid), json.dumps(result))
        with self.assertRaises(ValueError):
            self.api(A, approve)

    def test_expiry_cancel_and_replay(self):
        issue = self.api(A, {"action": "issue"})
        code = issue["code"]
        revoke = {"action": "revoke", "ref": issue["invite"]["ref"]}
        with self.assertRaises(ValueError):
            self.api(C, revoke)
        self.api(A, revoke)
        with self.assertRaises(ValueError):
            self.api(B, {"action": "preview", "code": code})
        with patch("service.friends.time.time", return_value=100000):
            code = self.api(A, {"action": "issue"})["code"]
            ref = self.request(B, C)
        with patch("service.friends.time.time", return_value=100000 + LIFETIME):
            with self.assertRaises(ValueError):
                self.api(C, {"action": "preview", "code": code})
            with self.assertRaises(ValueError):
                self.api(B, {"action": "approve", "ref": ref, "consent": True})
            self.assertFalse(self.api(B)["incoming"])
        for who in (A, B):
            ref = self.request()
            self.api(who, {"action": "remove", "ref": ref})
            self.assertFalse(self.api(A)["incoming"] or self.api(B)["outgoing"])
            with self.assertRaises(ValueError):
                self.api(A, {"action": "approve", "ref": ref, "consent": True})

    def test_scope_is_bilateral_removal_and_disable(self):
        ref = self.connect()
        self.connect(B, C)
        self.assertEqual(len(self.api(B)["friends"]), 2)
        self.assertEqual([f["alias"] for f in self.api(C)["friends"]], ["Юг"])
        self.assertNotIn("Зенит", json.dumps(self.api(A), ensure_ascii=False))
        remove = {"action": "remove", "ref": ref}
        with self.assertRaises(ValueError):
            self.api(C, remove)
        self.api(B, remove)
        self.assertFalse(self.api(A)["friends"])
        self.assertEqual(len(self.api(B)["friends"]), 1)
        self.request(A, B)
        code = self.api(B, {"action": "issue"})["code"]
        state = self.api(B, {"action": "disable"})
        self.assertFalse(state["friends"] or state["outgoing"] or state["alias"] or state["invite"])
        self.assertFalse(self.api(A)["incoming"] or self.api(C)["friends"])
        with self.assertRaises(ValueError):
            self.api(C, {"action": "preview", "code": code})

    def test_one_winner_and_no_reverse_duplicate(self):
        code = self.api(A, {"action": "issue"})["code"]

        def claim(uid):
            try:
                self.api(uid, {"action": "request", "code": code, "owner": "Север", "consent": True})
                return uid
            except ValueError:
                return None

        with ThreadPoolExecutor(max_workers=2) as workers:
            winner, = filter(None, workers.map(claim, (B, C)))
        self.assertEqual(len(self.api(A)["incoming"]), 1)
        reverse = self.api(winner, {"action": "issue"})
        with self.assertRaises(ValueError):
            self.api(A, {"action": "request", "code": reverse["code"],
                         "owner": reverse["alias"], "consent": True})

    def test_validation_and_lookup_limit(self):
        for invalid in [{}, {"action": []}, {"action": "friends", "guest": 5},
                        {"action": "remove", "ref": []},
                        *[{"action": "alias", "alias": x} for x in
                          (" ", [], "a", "@name", "123456789", "some12345678", "<i>test</i>", "a"*25)]]:
            with self.assertRaises(ValueError):
                self.api(A, invalid)
        code = self.api(A, {"action": "issue"})["code"]
        with patch("service.friends.time.time", return_value=123456):
            for _ in range(20):
                with self.assertRaises(ValueError):
                    self.api(B, {"action": "preview", "code": "bad"})
            with self.assertRaisesRegex(ValueError, "минуту"):
                self.api(B, {"action": "preview", "code": code})
            self.assertEqual(self.api(C, {"action": "preview", "code": code})["preview"]["alias"], "Север")
        self.assertEqual(self.api(B, {"action": "preview", "code": code})["preview"]["alias"], "Север")

    def test_read_only_week_boundaries_and_no_private_details(self):
        day = date.fromisoformat(today())
        first = day - timedelta(days=6)
        folder = self.root / "profiles" / str(B) / "vocabulary"
        folder.mkdir(parents=True)
        start = int(datetime.combine(first, time(4)).timestamp()) * 1000
        end = int(datetime.combine(day+timedelta(days=1), time(4)).timestamp()) * 1000
        with closing(sqlite3.connect(folder / "collection.anki2")) as db, db:
            db.execute("create table revlog(id integer primary key, ease integer)")
            db.executemany("insert into revlog values(?,?)",
                           [(start-1, 4), (start, 1), (start+1, 4), (end-2, 0), (end-1, 2), (end, 4)])
        with closing(sqlite3.connect(folder / "sets.sqlite")) as db, db:
            db.execute("create table activity(day text, area text, attempts integer, private_text text)")
            db.executemany("insert into activity values(?,?,?,'PRIVATE')", [
                ((first+timedelta(days=1)).isoformat(), "grammar", 2),
                ((first+timedelta(days=1)).isoformat(), "drills", 3),
                (today(), "reading", 2), (today(), "dialogues", 1), (today(), "other", 99),
                ((first-timedelta(days=1)).isoformat(), "reading", 12),
            ])
        before = {f.name: f.read_bytes() for f in folder.iterdir()}
        self.connect()
        friend = self.api(A)["friends"][0]
        self.assertEqual(friend["week"], {"days": 3, "cards": 3, "reading": 2, "tasks": 6})
        self.assertNotIn("PRIVATE", json.dumps(friend))
        self.assertEqual({f.name: f.read_bytes() for f in folder.iterdir()}, before)

    def test_open_collection_updates_and_undo_without_loading_a_peer(self):
        self.connect()
        with closing(Vocabulary(self.root / "profiles" / str(B) / "vocabulary")) as deck:
            api = Friends(self.root, opened={B: deck})
            with deck.library.db:
                record(deck.library.db, "reading", "secret_story", True)
            state = deck.grade(deck.view()["version"], 4)
            result = api(A)["friends"][0]
            self.assertEqual(result["week"], {"days": 1, "cards": 1, "reading": 1, "tasks": 0})
            deck.undo(state["version"])
            self.assertEqual(api(A)["friends"][0]["week"]["cards"], 0)
        self.assertEqual(self.api(A)["friends"][0]["week"]["cards"], 0)

    def test_api_requires_authorized_member_and_skips_anki(self):
        async def idle(*args, **kwargs):
            await asyncio.Event().wait()

        def signed(uid):
            fields = {"auth_date": str(int(clock.time())), "query_id": "test",
                      "user": json.dumps({"id": uid, "first_name": "Unshared", "username": "private_handle"})}
            key = hmac.digest(b"WebAppData", b"1:fake", "sha256")
            msg = "\n".join(f"{k}={v}" for k, v in sorted(fields.items()))
            fields["hash"] = hmac.new(key, msg.encode(), hashlib.sha256).hexdigest()
            return {"X-Telegram-Init-Data": urlencode(fields)}

        (self.root / "seed.apkg").touch()
        cfg = Settings(self.root, "1:fake", "https://example.org/", frozenset({A, B}))
        url = "/api/friends"
        with patch("service.main.serve_bot", idle), patch("service.main.Vocabulary") as opened, \
                TestClient(create(cfg)) as client:
            for method in ["GET", "POST"]:
                kwargs = {"json": {"action": "issue"}} if method == "POST" else {}
                self.assertEqual(client.request(method, url, **kwargs).status_code, 401)
                self.assertEqual(client.request(method, url, headers=signed(C), **kwargs).status_code, 403)
            response = client.get(url, headers=signed(A))
            self.assertEqual(response.status_code, 200)
            self.assertEqual(response.headers["Cache-Control"], "no-store")
            self.assertNotIn("Unshared", response.text)
            self.assertNotIn("private_handle", response.text)
            self.assertEqual(client.post(url, headers=signed(A), json={"action": "issue", "uid": B}).status_code, 422)
            issue = client.post(url, headers=signed(A), json={"action": "issue"}).json()
            self.assertIn("code", issue)
            self.assertIsNone(client.get(url, headers=signed(B)).json()["invite"])
            self.assertFalse(client.app.state.profiles.open)
            opened.assert_not_called()
