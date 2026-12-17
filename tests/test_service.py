import hashlib
import hmac
import json
import sqlite3
import os
import tempfile
import time
import unittest
from unittest.mock import AsyncMock, patch
from pathlib import Path
from urllib.parse import urlencode

from fastapi import HTTPException
from fastapi.testclient import TestClient
from anki.collection import Collection, ImportAnkiPackageRequest, ImportAnkiPackageOptions
from service.cards import Vocabulary, safe_text
from service.main import create, Settings, identity, Profiles
from service.cards import Conflict
from service.chat import Pairing, click, render
from service.invites import Invitations
from service.feedback import Feedback, TooSoon
from service.library import CATALOG, PHRASES, VERBS, VERB_TERMS, PHRASAL
from service.telegram import choose_set, deliver_next, serve_bot


EXTRA_COUNT = sum(len(g["items"]) for g in PHRASES) + len(VERBS)


class DeckTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.cfg = Settings(self.root, "", "", frozenset(), True)

    def test_authentication(self):
        cfg = Settings(self.root, "test-only", "", frozenset({11}))

        def signed(user, age):
            values = {"user": json.dumps({"id": user, "first_name": "Max"}),
                      "auth_date": str(int(time.time()) - age), "query_id": "sample"}
            data = "\n".join(f"{key}={values[key]}" for key in sorted(values))
            key = hmac.digest(b"WebAppData", cfg.token.encode(), "sha256")
            values["hash"] = hmac.new(key, data.encode(), hashlib.sha256).hexdigest()
            return urlencode(values)

        self.assertEqual(identity(cfg, signed(11, 1)), 11)
        invites = Invitations(self.root)
        self.addCleanup(invites.close)
        with self.assertRaises(HTTPException):
            identity(cfg, signed(13, 1), invites)
        self.assertTrue(invites.accept(13, invites.issue()[0]))
        self.assertEqual(identity(cfg, signed(13, 1), invites), 13)
        for raw in (signed(11, 3605), signed(11, -120), signed(13, 5), signed(11, 0)+"x", ""):
            with self.assertRaises(HTTPException):
                identity(cfg, raw)

    def test_pending_server_never_allows_empty_key(self):
        (self.root / "seed.apkg").touch()
        cfg = Settings(self.root, "", "https://example.org", frozenset(), invitations=True)
        with TestClient(create(cfg)) as client:
            self.assertEqual(client.get("/api/health").json(), {"ok": True, "bot": False})
            self.assertEqual(client.get("/api/vocabulary").status_code, 401)
            res = client.get("/api/vocabulary", headers={"X-Telegram-Init-Data": "test"})
            self.assertEqual(res.status_code, 503)
            self.assertFalse((self.root / "profiles").exists())

    def test_server_invitations(self):
        first = Invitations(self.root)
        self.addCleanup(first.close)
        other = Invitations(self.root)
        self.addCleanup(other.close)
        a, b = first.issue()
        self.assertNotIn(a, str(first.db.execute("select * from invites").fetchall()))
        self.assertTrue(other.accept(7, a))
        self.assertFalse(first.accept(8, a))
        self.assertFalse(other.accept(7, b))
        self.assertTrue(first.allowed(7))
        c, = first.issue()
        self.assertFalse(other.accept(8, b))
        first.db.execute("update invites set expires=0")
        self.assertFalse(other.accept(8, c))
        self.assertTrue(other.accept(8, first.issue()[0]))
        self.assertEqual(other.issue(), [])

    def test_public_registration(self):
        members = Invitations(self.root)
        for uid in (11, 12, 13, 11):
            members.register(uid)
        members.close()
        after_restart = Invitations(self.root)
        self.addCleanup(after_restart.close)
        for uid in (11, 12, 13):
            self.assertTrue(after_restart.allowed(uid))
        self.assertFalse(after_restart.allowed(14))

    def test_inbox(self):
        box = Feedback(self.root)
        self.addCleanup(box.close)
        old = box.issue()
        key = box.issue()
        self.assertFalse(box.activate(6, old))
        self.assertFalse(box.activate(6, "owner_"+"x"*32))
        self.assertTrue(box.activate(11, key))
        self.assertFalse(box.activate(6, key))
        self.assertIsNone(box.issue())
        self.assertEqual(box.add(6, "  Please add examples  "), 1)
        with self.assertRaises(TooSoon):
            box.add(6, "repeat")
        with self.assertRaises(ValueError):
            box.add(8, "  ")
        self.assertEqual(box.recent(6), [])
        self.assertEqual(box.recent(11), [(1, "Please add examples")])
        again = Feedback(self.root)
        self.addCleanup(again.close)
        self.assertEqual(again.owner(), 11)
        self.assertEqual(again.pending(), (1, "Please add examples"))

    def test_feedback_endpoint(self):
        (self.root / "seed.apkg").touch()
        cfg = Settings(self.root, "test-key", "https://example.org", frozenset(), public=True)
        async def idle(*args, **kwargs):
            import asyncio
            await asyncio.Event().wait()
        with patch("service.main.serve_bot",idle), TestClient(create(cfg)) as client:
            url = "/api/feedback"
            body = {"text":"I spotted a typo"}
            self.assertEqual(client.post(url, json=body).status_code,401)
            user = json.dumps({"id": 44,"first_name":"Test"})
            ts = int(time.time())
            key = hmac.digest(b"WebAppData", cfg.token.encode(), "sha256")
            sig = hmac.new(key, f"auth_date={ts}\nuser={user}".encode(), hashlib.sha256).hexdigest()
            headers = {"X-Telegram-Init-Data":urlencode({"user":user,"auth_date":ts,"hash":sig})}
            self.assertEqual(client.post(url, json=body, headers=headers).status_code, 403)
            members = Invitations(self.root)
            members.register(44)
            members.close()
            self.assertEqual(client.post(url, json=body, headers=headers).status_code, 200)
            self.assertEqual(client.post(url, json=body, headers=headers).status_code, 429)
            self.assertFalse((self.root / "profiles").exists())

    def test_review(self):
        with TestClient(create(self.cfg)) as client:
            url = "/api/vocabulary"
            start = client.get(url).json()
            self.assertEqual(start["counts"][0], 5)
            self.assertTrue(start["needs_choice"])
            self.assertEqual(len(start["card"]["intervals"]), 4)
            body = {"version":start["version"],"rating":3}
            response = client.post(url+"/answer", json=body)
            seen = response.json()
            self.assertFalse(seen["needs_choice"])  # An earlier client submitted a grade directly.
            self.assertEqual(seen["week"][-1]["reviews"], 1)
            self.assertEqual(client.post(url+"/answer", json=body).status_code, 409)
            recovered = client.post(url+"/undo", json={"version":seen["version"]}).json()
            self.assertEqual(recovered["week"][-1]["reviews"], 0)
            self.assertEqual(recovered["card"]["front"], start["card"]["front"])
            limited = client.post(url+"/limit", json={"version":recovered["version"],"number":0}).json()
            self.assertIsNone(limited["card"])
            added = client.post(url+"/add", json={
                "version":limited["version"],"word":"read",
                "sentence":"I read every day.", "answer":"читать"
            }).json()
            self.assertEqual(added["total"], 6 + EXTRA_COUNT)
        with TestClient(create(self.cfg)) as client:
            state = client.get(url).json()
            self.assertEqual(state["daily"], 0)
            self.assertEqual(state["total"], 6 + EXTRA_COUNT)

    def test_fsrs_and_import(self):
        s = Vocabulary(self.root / "first")
        try:
            s.grade(s.view()["version"], 3)
            data = json.loads(s.col.db.scalar("select data from cards where reps>0"))
            self.assertGreater(data["s"], 0)
            self.assertAlmostEqual(data["dr"], 0.9)
            path = self.root/"seed.apkg"
            path.write_bytes(s.export())
        finally:
            s.close()
        other = Vocabulary(self.root / "second", path)
        try:
            self.assertEqual(other.view()["seen"], 0)
            self.assertEqual(other.view()["total"], 5 + EXTRA_COUNT)
            self.assertFalse(other.col.db.scalar("select count(*) from revlog"))
        finally:
            other.close()
        recovered = Collection(str(self.root/"recovered.anki2"))
        try:
            recovered.import_anki_package(ImportAnkiPackageRequest(
                package_path=str(path), options=ImportAnkiPackageOptions(with_scheduling=True)))
            self.assertEqual(recovered.db.scalar("select count(*) from revlog"), 1)
        finally:
            recovered.close()

    def test_search_and_edit_api(self):
        with TestClient(create(self.cfg)) as client:
            start = client.get("/api/vocabulary").json()
            item = client.get("/api/library", params={"q":"тёплый"}).json()["results"][0]
            self.assertEqual(item["word"],"warm")
            self.assertEqual(client.get("/api/library?q=is+still+warm").json()["total"],1)
            self.assertIn("warm",client.get("/api/library/"+str(item["id"])).json()["back"])
            url="/api/library"
            new=client.post(url,json={"action":"create","version":start["version"],
                                     "cid":item["id"],"name":"Отпуск"}).json()
            self.assertEqual(client.get(url+"?key="+new["key"]).json()["total"],1)
            self.assertEqual(client.post(url,json={"action":"study","key":new["key"],
                                                    "version":new["state"]["version"]}).status_code,200)
            self.assertEqual(client.post(url,json={"action":"delete","key":new["key"],
                                                    "version":start["version"]}).status_code,409)

    def test_first_session_choice(self):
        with TestClient(create(self.cfg)) as client:
            def view():
                return client.get("/api/vocabulary").json()

            start = view()
            self.assertTrue(start["needs_choice"])
            self.assertEqual(client.get("/api/library?q=warm").json()["results"][0]["word"], "warm")
            created = client.post("/api/library", json={"action": "create", "name": "Лето",
                                  "version": start["version"]}).json()
            self.assertTrue(created["state"]["needs_choice"])
            body = {"action": "study", "key": created["key"], "version": view()["version"]}
            invalid = client.post("/api/library", json=body)
            self.assertEqual(invalid.status_code, 422)
            self.assertIn("добавь слова", invalid.json()["detail"])
            self.assertTrue(view()["needs_choice"])
            body["key"] = "all"
            chosen = client.post("/api/library", json=body).json()["state"]
            self.assertFalse(chosen["needs_choice"])
            self.assertEqual(chosen["seen"], 0)
            self.assertEqual(chosen["week"], start["week"])
        with TestClient(create(self.cfg)) as client:
            self.assertFalse(client.get("/api/vocabulary").json()["needs_choice"])

    def test_choice_migration(self):
        for case in ("reviewed", "selected", "new"):
            folder = self.root / case
            v = Vocabulary(folder)
            try:
                state = v.view()
                self.assertTrue(state["needs_choice"])
                if case == "reviewed":
                    v.grade(state["version"], 3)
                if case == "selected":
                    result = v.edit_set(state["version"], "create", name="На работе", cid=state["card"]["id"])
                    v.edit_set(result["state"]["version"], "study", result["key"])
                    self.assertFalse(v.view()["needs_choice"])
                before = v.view()
                with v.library.db:
                    v.library.db.execute("drop table preferences")  # Simulate pre-onboarding sets.sqlite.
            finally:
                v.close()
            reopened = Vocabulary(folder)
            try:
                after = reopened.view()
                self.assertEqual(after["needs_choice"], case == "new")
                for field in ("active", "seen", "week"):
                    self.assertEqual(before[field], after[field])
            finally:
                reopened.close()

    def test_set_switch_preserves_imported_memory(self):
        v = Vocabulary(self.root / "imported")
        try:
            state = v.view()
            cid = state["card"]["id"]
            v.grade(state["version"], 4)
            card = v.col.get_card(cid)
            # A restored memory estimate need not equal a refit of the current log.
            card.memory_state.stability = 142.5
            card.memory_state.difficulty = 7.2
            v.col.update_card(card)
            key = v.edit_set(v.view()["version"], "create", name="Выбор", cid=cid)["key"]
            def snapshot():
                return v.col.db.first("select type,queue,due,ivl,reps,flags,data from cards where id=?", cid)
            before = snapshot()
            for group in (key, "all", key):
                v.edit_set(v.view()["version"], "study", group)
                self.assertEqual(snapshot(), before)
                self.assertEqual(v.col.db.scalar("select count(*) from revlog"), 1)
        finally:
            v.close()

    def test_study_shared_card(self):
        home=self.root/"home"
        v=Vocabulary(home,limit=2)
        try:
            def change(action, *args, **kwargs):
                return v.edit_set(v.view()["version"], action, *args, **kwargs)
            initial=v.view()
            first=initial["card"]["id"]
            key=change("create", name="Мои слова",cid=first)["key"]
            other=change("create",name="Повтор",cid=first)["key"]
            with self.assertRaises(ValueError):
                change("create",name="повтор")
            with self.assertRaises(ValueError):
                change("delete","all")
            with self.assertRaises(ValueError):
                change("membership",key,cid=1,enabled=True)
            change("study",key)
            state=v.view()
            self.assertEqual(state["card"]["id"],first)
            self.assertEqual(state["counts"][0],1)
            v.grade(state["version"],3)
            self.assertEqual(v.view()["seen"],1)
            change("study",other)
            self.assertEqual(v.view()["counts"][0],0)
            change("study","all")
            self.assertEqual(v.view()["counts"][0],1)
            self.assertEqual(v.view()["week"][-1]["reviews"],1)
            change("rename",key,name="Лето")
            change("study",key)
            v.add(v.view()["version"],"It's summer now.","summer","лето")
            self.assertEqual(v.browse(key)["total"],2)
        finally:
            v.close()
        reopened=Vocabulary(home)
        try:
            self.assertEqual(reopened.view()["deck"],"Лето")
            self.assertEqual(reopened.browse(key)["total"],2)
            reopened.edit_set(reopened.view()["version"],"delete",key)
            self.assertEqual(reopened.view()["active"],"all")
            self.assertEqual(reopened.view()["total"],6+EXTRA_COUNT)
            self.assertEqual(reopened.view()["seen"],1)
            self.assertEqual(reopened.browse(other)["total"],1)
            self.assertEqual(reopened.col.db.scalar("select count(distinct did) from cards"),2)
            self.assertEqual(reopened.view()["main_count"], 6 + EXTRA_COUNT - len(VERBS))
        finally:
            reopened.close()

    def test_catalog(self):
        groups = CATALOG["topics"]
        for key in ("name", "key"):
            self.assertEqual(len({topic[key] for topic in groups}),len(groups))
        for topic in groups:
            self.assertEqual(len(topic["words"]),len(set(topic["words"])))
            self.assertTrue(topic["words"])
            self.assertIn(topic.get("section", "topics"), {"topics", "situations", "levels", "levels_all", "goals", "phrasal"})
        terms = {word for topic in groups for word in topic["words"]}
        self.assertGreaterEqual(len(terms), 4800)
        self.assertEqual(len({g["key"] for g in groups+PHRASES}), len(groups)+len(PHRASES))
        levels = [g for g in groups if g.get("section") == "levels"]
        self.assertEqual({g["key"] for g in levels}, {"level_a1", "level_a2", "level_b1", "level_b2", "level_c1", "level_c2"})
        level_words = [word for g in levels for word in g["words"]]
        self.assertEqual({g["key"]: len(g["words"]) for g in levels},
                         {"level_a1":780, "level_a2":1018, "level_b1":1975, "level_b2":2077,
                          "level_c1":1187, "level_c2":190})
        mixed = [w for g in groups if g.get("section")=="levels_all" for w in g["words"]]
        self.assertEqual(len(mixed),7500)
        self.assertEqual(len(set(mixed)),7500)
        self.assertEqual(set(level_words),{w for w in mixed if " " not in w})
        self.assertEqual(len(set(level_words)), len(level_words))
        self.assertTrue(VERB_TERMS.isdisjoint(level_words))
        self.assertEqual(sum(g.get("section") == "goals" for g in groups), 4)
        self.assertEqual(sum(g.get("section") == "phrasal" for g in groups), 7)
        self.assertTrue(all(VERB_TERMS.isdisjoint(g["words"]) for g in groups
                            if g.get("section") not in ("phrasal","levels_all")))
        self.assertTrue(set(CATALOG["icons"]) <= terms)
        sample = Path(os.getenv("TEST_SEED", ""))
        if sample.is_file():
            v = Vocabulary(self.root/"all-terms",sample)
            try:
                self.assertEqual(v.view()["total"], EXTRA_COUNT + (7278 if (Path(__file__).parents[1] / "service/vocabulary.json.gz").is_file() else 5542))
                self.assertEqual(len(v.browse()["groups"]),2+len(groups)+len(PHRASES))
                self.assertEqual(v.browse(PHRASAL)["total"],len(VERB_TERMS))
                self.assertEqual(v.browse("food","пицца")["results"][0]["word"],"pizza")
                sections = {g["key"]:g["section"] for g in v.browse()["groups"]}
                self.assertEqual(sections["cafe"], "situations")
                self.assertEqual(sections["food"], "topics")
                self.assertEqual(sections["agree"], "phrases")
                self.assertEqual(sections["goal_interview"], "goals")
                self.assertEqual(sections["level_b2"], "levels")
                self.assertEqual(sections["phrasal_work"], "phrasal")
                self.assertEqual(sections["all"], "all")
                self.assertEqual(sum(1 for e in v.library.entries.values() if e.icon), len(CATALOG["icons"]))
                for topic in groups:
                    expected = set(topic["words"])
                    if (Path(__file__).parents[1] / "service/vocabulary.json.gz").is_file():
                        self.assertFalse(expected - v.library.first.keys())
                    self.assertEqual(v.browse(topic["key"])["total"], len(expected & v.library.first.keys()))
                self.assertTrue(v.view()["needs_choice"])
                v.edit_set(v.view()["version"], "study", "cafe")
                self.assertIn(v.view()["card"]["id"], v.library.groups["cafe"][2])
                self.assertFalse(v.view()["needs_choice"])
            finally:
                v.close()

    def test_html(self):
        text = safe_text('<b onclick="test()">word</b><script>test()</script><img src=x> &lt;b&gt;')
        self.assertEqual(text, '<b>word</b> &lt;b&gt;')

    def test_one_time_invitations(self):
        db = sqlite3.connect(":memory:", isolation_level=None)
        self.addCleanup(db.close)
        p = Pairing(db)
        a, b = p.codes
        self.assertTrue(p.accept(23, a))
        self.assertFalse(p.accept(23, b))
        self.assertFalse(p.accept(24, a))
        self.assertFalse(p.allowed(24))
        after_restart = Pairing(db)
        self.assertFalse(after_restart.accept(24, b))
        self.assertTrue(after_restart.allowed(23))
        self.assertTrue(after_restart.accept(24, after_restart.codes[0]))
        self.assertFalse(Pairing(db).codes)


class PrivateProfiles(unittest.IsolatedAsyncioTestCase):
    async def test_feedback_delivery(self):
        with tempfile.TemporaryDirectory() as td:
            box = Feedback(Path(td))
            try:
                fake = AsyncMock()
                box.add(701, "Sample")
                self.assertFalse(await deliver_next(fake, box))
                box.activate(5, box.issue())
                fake.send_message.side_effect = TimeoutError()
                with self.assertRaises(TimeoutError):
                    await deliver_next(fake, box)
                self.assertIsNotNone(box.pending())
                fake.send_message.side_effect = None
                self.assertTrue(await deliver_next(fake, box))
                self.assertFalse(await deliver_next(fake, box))
                self.assertEqual(fake.send_message.call_args.args, (5,"Отзыв №1\n\nSample"))
            finally:
                box.close()

    async def test_public_bot_commands(self):
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            membership = Invitations(root)
            box = Feedback(root)
            try:
                from aiogram.types import Update, Message, User, Chat
                from datetime import datetime
                cfg = Settings(root,"1:fake","https://example.org/",frozenset(),public=True)
                async def simulate(dp,bot,**kwargs):
                    for idx, msg in enumerate(["/start","/start","/start","/feedback","Note for developer",
                                               "/start friend_ABCDEFGH23456789", "/start friend_short"],1):
                        uid = min(3,idx)
                        message = Message(message_id=idx, date=datetime.now(), chat=Chat(id=uid,type="private"),
                                          from_user=User(id=uid,is_bot=False,first_name="A"), text=msg)
                        await dp.feed_update(bot, Update(update_id=idx,message=message))
                with patch("aiogram.Bot.get_webhook_info", AsyncMock(return_value=type("Hook",(),{"url":""})())), \
                     patch("aiogram.Bot.set_chat_menu_button",AsyncMock()), \
                     patch("aiogram.Bot.set_my_commands",AsyncMock()), \
                     patch("aiogram.Bot.__call__",AsyncMock()) as sends, \
                     patch("aiogram.Dispatcher.start_polling",simulate):
                    await serve_bot(cfg,None,pairing=membership,feedback=box)
                welcome = sends.await_args_list[0].args[0]
                self.assertIn("catch", welcome.text)
                self.assertIn("FSRS", welcome.text)
                self.assertIn("5 542", welcome.text)
                self.assertIn("<tg-spoiler>", welcome.text)
                self.assertLess(len(welcome.text), 1100)
                self.assertEqual(welcome.parse_mode,"HTML")
                self.assertEqual(welcome.reply_markup.inline_keyboard[1][1].callback_data,"about:deck")
                self.assertEqual(welcome.reply_markup.inline_keyboard[0][0].web_app.url,cfg.url)
                invite = sends.await_args_list[-2].args[0]
                self.assertIn("приглашение",invite.text)
                self.assertEqual(invite.reply_markup.inline_keyboard[0][0].web_app.url,
                                 cfg.url+"#friend=ABCDEFGH23456789")
                self.assertEqual(sends.await_args_list[-1].args[0].text, welcome.text)
                self.assertTrue(all(membership.allowed(uid) for uid in [1,2,3]))
                self.assertIsNone(box.owner())
                self.assertEqual(box.pending(),(1,"Note for developer"))
            finally:
                box.close()
                membership.close()

    async def test_chat(self):
        with tempfile.TemporaryDirectory() as tmp:
            store = Profiles(Settings(Path(tmp),"","",frozenset(),True))
            try:
                def button(view, row=0, col=0):
                    return view["reply_markup"].inline_keyboard[row][col].callback_data
                first = render(await store.call(1, "view"))
                self.assertNotIn("тёплый", first["text"])
                answer = await click(store, 1, button(first))
                self.assertIn("тёплый", answer["text"])
                self.assertIn("молоко", answer["text"])
                short = await click(store, 1, button(answer))
                self.assertNotIn("молоко", short["text"])
                self.assertEqual((await click(store, 1, button(short)))["text"], answer["text"])
                grade = button(answer,2)
                self.assertLessEqual(len(grade.encode()),64)
                second = await click(store, 1, grade)
                with self.assertRaises(Conflict):
                    await click(store, 1, grade)
                restored = await click(store, 1, button(second, -1))
                self.assertEqual(restored["text"], answer["text"])
            finally:
                await store.close()

    async def test_separate_collections(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            source = Vocabulary(root/"source")
            try:
                (root/"seed.apkg").write_bytes(source.export())
            finally:
                source.close()
            store = Profiles(Settings(root,"test","",frozenset({5,6})))
            store.max_open = 1
            try:
                first = await store.call(5,"view")
                personal = await store.call(5, "edit_set", first["version"], "create", "all",
                                            "Private", first["card"]["id"])
                self.assertTrue(personal["state"]["needs_choice"])
                message = await choose_set(store, 5, f"s:{personal['state']['version']}:{personal['key']}")
                self.assertIn("Private", message["text"])
                other_groups = (await store.call(6,"browse"))["groups"]
                self.assertTrue((await store.call(6,"view"))["needs_choice"])
                self.assertFalse(any(group["mine"] for group in other_groups))
                self.assertNotIn("Private", [group["name"] for group in other_groups])
                first = await store.call(5,"view")
                self.assertFalse(first["needs_choice"])
                self.assertEqual(first["active"], personal["key"])
                self.assertEqual((await store.call(5,"browse"))["groups"][-1]["name"], "Private")
                await store.call(5,"grade",first["version"],4)
                self.assertEqual((await store.call(6,"view"))["seen"],0)
                self.assertEqual((await store.call(5,"view"))["seen"],1)
                self.assertEqual(len(store.open), 1)
                self.assertEqual((await store.call(6,"view"))["seen"],0)
                self.assertTrue(list((root/"profiles"/"5"/"backups").glob("*.apkg")))
            finally:
                await store.close()


if __name__ == "__main__":
    unittest.main()
