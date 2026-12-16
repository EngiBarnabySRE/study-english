import hashlib
import hmac
import json
import sqlite3
import tempfile
import time
import unittest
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

    def test_review(self):
        with TestClient(create(self.cfg)) as client:
            url = "/api/vocabulary"
            start = client.get(url).json()
            self.assertEqual(start["counts"][0], 5)
            self.assertEqual(len(start["card"]["intervals"]), 4)
            body = {"version":start["version"],"rating":3}
            response = client.post(url+"/answer", json=body)
            seen = response.json()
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
            self.assertEqual(added["total"], 6)
        with TestClient(create(self.cfg)) as client:
            state = client.get(url).json()
            self.assertEqual(state["daily"], 0)
            self.assertEqual(state["total"], 6)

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
            self.assertEqual(other.view()["total"], 5)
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
                more = await click(store, 1, button(answer))
                self.assertIn("молоко", more["text"])
                grade = button(more,2)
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
            try:
                first = await store.call(5,"view")
                await store.call(5,"grade",first["version"],4)
                self.assertEqual((await store.call(6,"view"))["seen"],0)
                self.assertEqual((await store.call(5,"view"))["seen"],1)
                self.assertTrue(list((root/"profiles"/"5"/"backups").glob("*.apkg")))
            finally:
                await store.close()


if __name__ == "__main__":
    unittest.main()
