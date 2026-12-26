"""Sign-in of the Android app: only the learner who sees the number can confirm it."""
from pathlib import Path
import sqlite3
import tempfile
import unittest
from contextlib import closing
from unittest.mock import patch

from fastapi.testclient import TestClient

from service import app_content
from service.devices import CODE, MAX_DEVICES, MAX_WAITING, MAX_WAITING_HERE, Busy, Devices, Expired
from service.main import Settings, create
from service.telegram import app_answer, app_question


class DevicesTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name).resolve()
        self.devices = Devices(self.root)

    def enter(self, uid):
        login = self.devices.begin()
        self.assertTrue(self.devices.confirm(login["code"], uid, login["number"]))
        return self.devices.check(login["secret"])

    def test_sign_in(self):
        login = self.devices.begin()
        self.assertTrue(CODE.fullmatch(login["code"]))
        self.assertEqual(self.devices.check(login["secret"]), (None, None))
        self.assertIsNone(self.devices.owner(login["secret"]))
        numbers = self.devices.ask(login["code"])
        self.assertEqual(len(set(numbers)), 6)
        self.assertIn(login["number"], numbers)
        self.devices.confirm(login["code"], 7, login["number"])
        for call in (lambda: self.devices.ask(login["code"]), lambda: self.devices.confirm(login["code"], 8, login["number"])):
            with self.assertRaises(Expired):
                call()
        token, account = self.devices.check(login["secret"])
        self.assertEqual(self.devices.owner(token)[0], 7)
        # The answer got lost, and the phone asks again.
        self.assertEqual(self.devices.check(login["secret"]), (token, account))
        again, same = self.enter(7)
        other = self.enter(8)[1]
        self.assertEqual(account, same)
        self.assertNotEqual(account, other)
        self.assertNotEqual(token, again)
        with closing(sqlite3.connect(self.devices.file)) as db:
            stored = "\n".join(db.iterdump())
        for secret in (token, again, login["secret"], login["code"]):
            self.assertNotIn(secret, stored)

    def test_wrong_number_late_answer_and_too_many(self):
        login = self.devices.begin()
        self.assertFalse(self.devices.confirm(login["code"], 7, login["number"] + 1))
        with self.assertRaises(Expired):
            self.devices.confirm(login["code"], 7, login["number"])
        with self.assertRaises(Expired):
            self.devices.check(login["secret"])
        login = self.devices.begin()
        with patch("service.devices.time.time", return_value=2_000_000_000), self.assertRaises(Expired):
            self.devices.confirm(login["code"], 7, login["number"])
        for _ in range(MAX_WAITING_HERE - 1):
            self.devices.begin()
        with self.assertRaises(Busy):
            self.devices.begin()
        # One address can't close the entrance for everybody.
        for number in range(MAX_WAITING - MAX_WAITING_HERE):
            self.devices.begin(f"192.0.2.{number}")
        with self.assertRaises(Busy):
            self.devices.begin("198.51.100.1")

    def test_old_phones_leave_and_logout(self):
        tokens = []
        for number in range(MAX_DEVICES + 2):
            with patch("service.devices.time.time", return_value=1_800_000_000 + number):
                tokens.append(self.enter(7)[0])
        with patch("service.devices.time.time", return_value=1_800_000_100):
            self.assertEqual([bool(self.devices.owner(token)) for token in tokens], [False] * 2 + [True] * MAX_DEVICES)
        stranger = self.enter(8)[0]
        self.assertEqual(self.devices.forget(8, tokens[-1]), 0)
        self.assertEqual(self.devices.forget(7, tokens[-1]), 1)
        self.assertIsNone(self.devices.owner(tokens[-1]))
        self.assertEqual(self.devices.forget(7), MAX_DEVICES - 1)
        self.assertEqual(self.devices.count(7), 0)
        self.assertEqual(self.devices.owner(stranger)[0], 8)

    def test_bot_asks_for_the_number(self):
        login = self.devices.begin()
        question = app_question(self.devices, login["code"])
        rows = question["reply_markup"].inline_keyboard
        self.assertEqual([len(row) for row in rows], [3, 3, 1])
        self.assertNotIn(str(login["number"]), question["text"])
        self.assertTrue(all(len(button.callback_data.encode()) <= 64 for row in rows for button in row))
        data = next(b.callback_data for b in rows[0] + rows[1] if b.text == str(login["number"]))
        self.assertIn("подключён", app_answer(self.devices, 7, data))
        self.assertIn("устарела", app_answer(self.devices, 7, data))
        login = self.devices.begin()
        rows = app_question(self.devices, login["code"])["reply_markup"].inline_keyboard
        self.assertIn("отменён", app_answer(self.devices, 7, rows[2][0].callback_data))
        self.assertIn("устарела", app_question(self.devices, login["code"])["text"])


class AppServerTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name).resolve()

    def client(self, **settings):
        (self.root / "seed.apkg").touch()
        return self.enterContext(TestClient(create(Settings(self.root, "", "https://example.org", **settings))))

    def test_demo_phone_exchanges_data(self):
        client = self.client(users=frozenset(), demo=True)
        login = client.post("/api/app/login", json={}).json()
        answer = client.post("/api/app/check", json={"secret": login["secret"]}).json()
        head = {"Authorization": "Bearer " + answer["token"]}
        self.assertEqual(client.post("/api/app/check", json={"secret": "x" * 43}).status_code, 410)
        first = client.post("/api/app/sync", json={}, headers=head)
        self.assertEqual(first.status_code, 200)
        data = first.json()
        self.assertTrue(data["full"] and data["rows"])
        self.assertIsNone(data["release"])
        again = client.post("/api/app/sync", json={"cursor": {k: data[k] for k in ("epoch", "seq", "mark")}}, headers=head).json()
        self.assertEqual((again["full"], again["rows"]), (False, []))
        pack = client.get("/api/app/content", headers=head).json()
        self.assertEqual(pack["mark"], data["content"])
        self.assertIn("course", pack["items"])
        self.assertEqual(client.get("/api/friends", headers=head).status_code, 200)
        for wrong in (b"[1", b"[]", b'{"changes":[1],"batch":"00000000"}', b'{"cursor":{"epoch":1,"seq":"x"},"changes":[{"t":"x","k":[]}],"batch":"00000000"}'):
            self.assertIn(client.post("/api/app/sync", content=wrong, headers=head).status_code, (422, 503), wrong)
        self.assertEqual(client.post("/api/app/logout", headers=head).status_code, 200)
        for path in ("/api/app/sync", "/api/app/audio"):
            self.assertEqual(client.post(path, json={"names": ["x"]}, headers=head).status_code, 401)
        self.assertEqual(client.get("/api/app/content", headers=head).status_code, 401)
        self.assertEqual(client.post("/api/app/check", json={"secret": login["secret"]}).status_code, 410)

    def test_only_allowed_learners_and_no_bot(self):
        client = self.client(users=frozenset({7}))
        self.assertEqual(client.post("/api/app/login", json={}).status_code, 503)
        devices = Devices(self.root)
        for uid, status in ((7, 200), (8, 403)):
            login = devices.begin()
            devices.confirm(login["code"], uid, login["number"])
            head = {"Authorization": "Bearer " + devices.check(login["secret"])[0]}
            self.assertEqual(client.get("/api/app/content", headers=head).status_code, status)
            self.assertEqual(client.get("/api/friends", headers=head).status_code, status)
        for value in ("", "Bearer", "Bearer x", "Basic " + "a" * 40, "Bearer " + "я" * 30):
            self.assertEqual(client.post("/api/app/sync", json={}, headers={"Authorization": value.encode()}).status_code, 401)

    def test_download_of_the_app(self):
        client, folder = self.client(users=frozenset({7})), self.root / "app"
        folder.mkdir()
        with patch.object(app_content, "DOWNLOADS", folder):
            self.assertIsNone(app_content.release())
            (folder / "engitutor-2.apk").write_bytes(b"apk")
            (folder / "app.json").write_bytes(b'{"build":2,"version":"1.1","file":"engitutor-2.apk","notes":"x"}')
            self.assertEqual(app_content.release()["build"], 2)
            self.assertEqual(client.get("/app/engitutor-2.apk").content, b"apk")
            for name in ("app.json", "..%2Fdevices.sqlite", "missing.apk", ".apk"):
                self.assertEqual(client.get("/app/" + name).status_code, 404)
            (folder / "app.json").write_bytes(b'{"build":2,"version":"1.1","file":"../devices.sqlite"}')
            self.assertIsNone(app_content.release())
