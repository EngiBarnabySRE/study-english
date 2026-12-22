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
from unittest.mock import Mock, patch
from urllib.parse import urlencode

from fastapi.testclient import TestClient

from service.activity import record, today
from service.cards import Vocabulary
from service.friends import Friends, LIFETIME, _totals, weekly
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
        with patch("service.friends._totals", wraps=_totals) as totals:
            pending = self.api(B, request)
            self.assertEqual(totals.call_count, 1)
            self.assertEqual(totals.call_args.args[0].parent.name, str(B))
        self.assertFalse(pending["friends"])
        self.assertEqual(set(pending["outgoing"][0]), {"ref", "alias", "expires", "mine", "theirs"})
        self.assertFalse(pending["outgoing"][0]["mine"] or pending["outgoing"][0]["theirs"])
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
        self.assertEqual(set(peer), {"ref", "alias", "week", "mine", "theirs"})
        self.assertFalse(peer["mine"] or peer["theirs"])
        self.assertEqual(peer["alias"], "Юг")
        self.assertEqual(set(peer["week"]), {"days", "cards", "written", "reading", "tasks"})
        for uid in (A, B, C):
            self.assertNotIn(str(uid), json.dumps(result))
        with self.assertRaises(ValueError):
            self.api(A, approve)

    def test_preview_without_alias_does_not_consume_code_or_grant_access(self):
        code = self.api(A, {"action": "issue"})["code"]
        preview = self.api(9, {"action": "preview", "code": code})
        self.assertIsNone(preview["alias"])
        self.assertEqual(set(preview["preview"]), {"alias", "expires"})
        self.assertEqual(preview["preview"]["alias"], "Север")
        request = {"action": "request", "owner": "Север", "code": code, "consent": True}
        with self.assertRaises(ValueError):
            self.api(9, request)
        self.api(9, {"action": "alias", "alias": "Апрель"})
        self.assertEqual(len(self.api(9, request)["outgoing"]), 1)

    def test_inline_alias_is_atomic_and_never_renames_an_existing_member(self):
        with self.assertRaises(ValueError):
            self.api(10, dict(action="issue", alias="!"))
        self.assertIsNone(self.api(10)["alias"])
        invitation = self.api(10, dict(action="issue", alias="  Первый   друг "))
        self.assertEqual(invitation["alias"], "Первый друг")
        request = dict(action="request", alias="Второй", owner="Другой",
                       code=invitation["code"], consent=True, history=False)
        with self.assertRaises(ValueError):
            self.api(11, request)
        self.assertIsNone(self.api(11)["alias"])
        request["owner"] = invitation["alias"]
        with self.assertRaisesRegex(ValueError, "Обнови"):
            self.api(B, request)
        self.assertEqual(self.api(B)["alias"], "Юг")
        sent = self.api(11, request)
        self.assertEqual(sent["alias"], "Второй")
        self.assertFalse(sent["outgoing"][0]["mine"])
        self.assertEqual(self.api(10)["incoming"][0]["alias"], "Второй")
        with self.assertRaisesRegex(ValueError, "Обнови"):
            self.api(B, dict(action="issue", alias="Другой"))
        self.assertIn("code", self.api(B, dict(action="issue", alias=" Юг ")))
        code = self.api(C, dict(action="issue"))["code"]
        self.assertIn("outgoing", self.api(A, dict(action="request", alias="Север",
                                                   owner="Зенит", consent=True, code=code)))

    def test_old_schema_and_old_pending_requests_stay_weekly(self):
        folder = self.root / "legacy"
        folder.mkdir()
        api = Friends(folder)
        with closing(sqlite3.connect(api.file)) as db, db:
            db.executescript("""
                create table aliases(uid integer primary key, name text not null);
                create table connections(ref text primary key,owner integer not null,
                                         guest integer not null,expires integer,check(owner<>guest));
            """)
            db.executemany("insert into aliases values(?,?)", [(A,"Север"), (B,"Юг"), (C,"Зенит")])
            db.execute("insert into connections values('old',?,?,null)", (A, B))
            db.execute("insert into connections values('pending',?,?,?)", (A, C, int(clock.time())+900))
        snapshot = api(A)
        self.assertEqual(set(snapshot["periods"]), {"30", "90", "0"})
        self.assertEqual(snapshot["friends"][0]["ref"], "old")
        self.assertFalse(snapshot["friends"][0]["mine"] or snapshot["friends"][0]["theirs"])
        self.assertNotIn("periods", snapshot["friends"][0])
        self.assertNotIn("week", snapshot["incoming"][0])
        api(A, {"action": "approve", "ref": "pending", "consent": True, "history": True})
        peer = api(C)["friends"][0]
        self.assertTrue(peer["theirs"])
        self.assertFalse(peer["mine"])
        self.assertNotIn("periods", peer)
        self.assertNotIn("periods", api(B)["friends"][0])
        with closing(sqlite3.connect(api.file)) as db:
            self.assertEqual([r[1] for r in db.execute("pragma table_info(connections)")],
                             ["ref", "owner", "guest", "expires"])

    def test_history_requires_both_and_can_be_withdrawn_independently(self):
        code = self.api(A, {"action": "issue"})["code"]
        request = dict(action="request", code=code, owner="Север", consent=True, history=True)
        for value in (1, None, "true", []):
            with self.assertRaises(ValueError):
                self.api(B, {**request, "history": value})
        outgoing, = self.api(B, request)["outgoing"]
        incoming, = self.api(A)["incoming"]
        self.assertEqual((outgoing["mine"], outgoing["theirs"]), (True, False))
        self.assertEqual((incoming["mine"], incoming["theirs"]), (False, True))
        self.assertNotIn("periods", incoming)
        ref = incoming["ref"]
        change = dict(action="history", ref=ref, consent=True)
        for who in (A, B, C):
            with self.assertRaises(ValueError):
                self.api(who, change)
        approve = dict(action="approve", ref=ref, consent=True)
        with self.assertRaises(ValueError):
            self.api(A, {**approve, "history": 1})
        with patch("service.friends._totals", wraps=_totals) as totals:
            peer = self.api(A, approve)["friends"][0]
            self.assertEqual(totals.call_count, 2)
            self.assertFalse(totals.call_args.kwargs["history"])
        self.assertTrue(peer["theirs"])
        self.assertNotIn("periods", peer)
        for uid, invalid in ((C, change), (A, {**change, "consent": 1}),
                             (A, {**change, "uid": B}), (A, {**change, "history": True})):
            with self.assertRaises(ValueError):
                self.api(uid, invalid)
        peer = self.api(A, change)["friends"][0]
        self.assertTrue(peer["mine"] and peer["theirs"])
        self.assertEqual(set(peer["periods"]), {"30", "90", "0"})
        self.assertIn("periods", self.api(B)["friends"][0])
        self.connect(A, C)
        self.assertNotIn("periods", self.api(C)["friends"][0])
        peer = self.api(B, {**change, "consent": False})["friends"][0]
        self.assertEqual((peer["mine"], peer["theirs"]), (False, True))
        self.assertNotIn("periods", peer)
        self.assertIn("week", peer)
        self.assertTrue(all("periods" not in p for p in self.api(A)["friends"]))
        self.api(B, change)
        self.api(A, {"action": "remove", "ref": ref})
        with self.assertRaises(ValueError):
            self.api(B, change)
        self.connect(A, B)
        self.assertNotIn("periods", self.api(B)["friends"][0])
        with closing(sqlite3.connect(self.api.file)) as db:
            self.assertEqual(db.execute("select count(*) from history_consent").fetchone()[0], 0)

    def test_callback_runs_once_after_commit_and_failure_keeps_request(self):
        code = self.api(A, {"action": "issue"})["code"]
        observed = []

        def notify(uid, ref):
            with closing(sqlite3.connect(self.api.file, timeout=0.1)) as db:
                db.execute("begin immediate")
                observed.append((uid, ref, db.execute(
                    "select owner,guest from connections where ref=?", (ref,)).fetchone()))
            raise RuntimeError("private failure")

        self.api.on_request = Mock(side_effect=notify)
        request = dict(action="request", code=code, owner="Север", consent=True, history=True)
        self.api(B, {"action": "preview", "code": code})
        with patch.object(self.api, "_snapshot", side_effect=RuntimeError):
            with self.assertRaises(RuntimeError):
                self.api(B, request)
        self.api.on_request.assert_not_called()
        with self.assertLogs(level="WARNING") as warnings:
            response = self.api(B, request)
        self.assertNotIn("private failure", str(warnings.output))
        self.assertNotIn("_notice", response)
        self.assertNotIn(str(A), json.dumps(response))
        ref = response["outgoing"][0]["ref"]
        self.assertEqual(observed, [(A, ref, (A, B))])
        with self.assertRaises(ValueError):
            self.api(C, request)
        self.api(A, dict(action="approve", ref=ref, consent=True))
        self.api(A, dict(action="history", ref=ref, consent=True))
        self.api.on_request.assert_called_once_with(A, ref)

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
            db.execute("create table revlog(id integer primary key, ease integer, type integer default 1)")
            db.executemany("insert into revlog(id,ease) values(?,?)",
                           [(start-1, 4), (start, 1), (start+1, 4), (end-2, 0), (end-1, 2), (end, 4)])
        with closing(sqlite3.connect(folder / "sets.sqlite")) as db, db:
            db.execute("create table activity(day text, area text, attempts integer, item text, correct integer, private_text text)")
            db.executemany("insert into activity values(?,?,?,?,?,'PRIVATE')", [
                ((first+timedelta(days=1)).isoformat(), "grammar", 2, "gap", 2),
                # Only words written from their meaning count as written. Mistakes stay private.
                ((first+timedelta(days=1)).isoformat(), "drills", 1, "choice", 1),
                ((first+timedelta(days=1)).isoformat(), "drills", 2, "reverse", 1),
                (today(), "reading", 2, "x", 2), (today(), "dialogues", 1, "x", 1), (today(), "other", 99, "gap", 99),
                ((first-timedelta(days=1)).isoformat(), "reading", 12, "x", 12),
            ])
        before = {f.name: f.read_bytes() for f in folder.iterdir()}
        self.connect()
        friend = self.api(A)["friends"][0]
        self.assertEqual(friend["week"], {"days": 3, "cards": 3, "written": 1, "reading": 2, "tasks": 6})
        self.assertNotIn("PRIVATE", json.dumps(friend))
        self.assertEqual({f.name: f.read_bytes() for f in folder.iterdir()}, before)

    def test_periods_use_distinct_study_days_and_both_explicit_approvals(self):
        day = date(2024, 3, 2)
        folder = self.root / "profiles" / str(B) / "vocabulary"
        folder.mkdir(parents=True)

        def stamp(ago):
            return int(datetime.combine(day - timedelta(days=ago), time(4)).timestamp()) * 1000

        with closing(sqlite3.connect(folder / "collection.anki2")) as db, db:
            db.execute("create table revlog(id integer primary key, type integer, ease integer)")
            db.executemany("insert into revlog values(?,?,?)", [
                (stamp(-1), 0, 4), (stamp(-1)-1, 0, 1), (stamp(6), 1, 2), (stamp(6)-1, 2, 3),
                (stamp(29), 3, 4), (stamp(29)-1, 1, 1), (stamp(89), 2, 2), (stamp(89)-1, 0, 3),
                (stamp(700), 1, 4), (stamp(1), 4, 1), (stamp(1)+1, 1, 0), (stamp(1)+2, 5, 4)])
        with closing(sqlite3.connect(folder / "sets.sqlite")) as db, db:
            db.execute("create table activity(day text, area text, attempts integer, item text, correct integer)")
            events = [(0,"reading",2), (3,"reading",1), (7,"reading",5), (30,"reading",6),
                      (90,"reading",8), (999,"reading",7), (6,"grammar",2), (29,"grammar",3),
                      (30,"grammar",4), (6,"drills",2), (89,"dialogues",1), (2,"other",9),
                      (4,"drills",0), (-1,"reading",11)]
            db.executemany("insert into activity values(?,?,?,?,?)",
                           [((day-timedelta(days=ago)).isoformat(), area, n, "gap" if area == "drills" else "sensitive", n) for ago,area,n in events])
        week = dict(days=3, cards=2, written=2, reading=3, tasks=4)
        periods = {"30": dict(days=5, cards=4, written=2, reading=8, tasks=7),
                   "90": dict(days=7, cards=6, written=2, reading=14, tasks=12),
                   "0": dict(days=10, cards=8, written=2, reading=29, tasks=12)}
        self.assertEqual(weekly(folder, day.isoformat()), week)
        with patch("service.friends.today", return_value=day.isoformat()):
            code = self.api(A, {"action": "issue"})["code"]
            sent = self.api(B, dict(action="request", code=code, consent=True, owner="Север", history=True))
            self.assertEqual(sent["self"], week)
            self.assertEqual(sent["periods"], periods)
            ref = sent["outgoing"][0]["ref"]
            self.assertNotIn("periods", self.api(A)["incoming"][0])
            approved = self.api(A, dict(action="approve", ref=ref, consent=True, history=True))
            self.assertEqual(self.api(A), approved)
            peer, = approved["friends"]
            self.assertEqual(peer["week"], week)
            self.assertEqual(peer["periods"], periods)
            self.assertTrue(peer["mine"] and peer["theirs"])
            self.assertNotIn("sensitive", json.dumps(approved))
            for uid in (A, B):
                self.assertNotIn(str(uid), json.dumps(approved))

    def test_unavailable_profile_allows_withdrawal_and_disable_cleans_permissions(self):
        ref = self.connect()
        folder = self.root / "profiles" / str(B) / "vocabulary"
        folder.mkdir(parents=True)
        for who in (A, B):
            self.api(who, dict(action="history", ref=ref, consent=True))
        peer = self.api(A)["friends"][0]
        self.assertIsNone(peer["week"])
        self.assertEqual(peer["periods"], {"0": None, "30": None, "90": None})
        self.api(B, dict(action="history", ref=ref, consent=False))
        self.assertNotIn("periods", self.api(A)["friends"][0])
        self.api(A, dict(action="disable"))
        self.assertFalse(list(folder.iterdir()))
        with closing(sqlite3.connect(self.api.file)) as db:
            self.assertEqual(db.execute("select count(*) from history_consent").fetchone()[0], 0)

    def test_open_collection_updates_and_undo_without_loading_a_peer(self):
        ref = self.connect()
        for who in (A, B):
            self.api(who, dict(action="history", ref=ref, consent=True))
        with closing(Vocabulary(self.root / "profiles" / str(B) / "vocabulary")) as deck:
            api = Friends(self.root, opened={B: deck})
            with deck.library.db:
                record(deck.library.db, "reading", "secret_story", True)
            state = deck.grade(deck.view()["version"], 4)
            result = api(A)["friends"][0]
            self.assertEqual(result["week"], {"days": 1, "cards": 1, "written": 0, "reading": 1, "tasks": 0})
            self.assertEqual(result["periods"]["0"], result["week"])
            deck.undo(state["version"])
            self.assertEqual(api(A)["friends"][0]["week"]["cards"], 0)
            self.assertEqual(api(A)["friends"][0]["periods"]["90"]["cards"], 0)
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
