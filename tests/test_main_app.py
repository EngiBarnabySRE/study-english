"""Signed Telegram launches against the ASGI app, without polling Telegram."""
import asyncio
import hmac
import json
from pathlib import Path
import tempfile
import time
import unittest
from unittest.mock import AsyncMock, patch
from urllib.parse import urlencode

from fastapi.testclient import TestClient

from service.invites import Invitations
from service.main import Settings, create


TOKEN = "1:fake"
HOST, GUEST, OTHER = 10010001, 20020002, 30030003


def signed(uid, start=None, *, age=0, replace_uid=None):
    fields = {"auth_date": str(int(time.time()) - age),
              "user": json.dumps({"id": uid, "first_name": "Private", "username": "unshared_handle"})}
    if start is not None:
        fields["start_param"] = start
    key = hmac.digest(b"WebAppData", TOKEN.encode(), "sha256")
    data = "\n".join(f"{name}={value}" for name, value in sorted(fields.items()))
    fields["hash"] = hmac.digest(key, data.encode(), "sha256").hex()
    if replace_uid is not None:
        fields["user"] = json.dumps({"id": replace_uid, "first_name": "Private"})
    return {"X-Telegram-Init-Data": urlencode(fields)}


async def idle(*_args, **_kwargs):
    await asyncio.Event().wait()


class MainAppTest(unittest.TestCase):
    def launch(self, public=True):
        root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        (root / "seed.apkg").touch()
        cfg = Settings(root, TOKEN, "https://example.org/", frozenset(),
                       public=public, invitations=not public)
        self.enterContext(patch("service.main.serve_bot", idle))
        self.client = self.enterContext(TestClient(create(cfg)))
        self.profiles = self.client.app.state.profiles
        self.profiles.main_app_enabled = True
        # The ASGI app owns its SQLite handle on another thread.
        self.members = Invitations(root)
        self.addCleanup(self.members.close)
        self.root = root

    def test_first_today_without_start_signs_up_only_the_signed_user(self):
        self.launch()
        headers = signed(GUEST)
        with patch.object(self.profiles, "call", AsyncMock(return_value={"ok": True})) as call:
            self.assertEqual(self.client.get("/api/reading", headers=headers).status_code, 403)
            self.assertEqual(self.client.post("/api/feedback", headers=headers,
                                              json={"text": "Test"}).status_code, 403)
            self.assertFalse(self.members.allowed(GUEST))
            call.assert_not_awaited()
            result = self.client.get(f"/api/today?uid={OTHER}", headers=headers)
            self.assertEqual(result.status_code, 200)
            call.assert_awaited_once_with(GUEST, "dashboard")
            self.assertTrue(self.members.allowed(GUEST))
            self.assertFalse(self.members.allowed(OTHER))
            self.assertEqual(self.client.get("/api/reading", headers=headers).status_code, 200)

    def test_first_friends_get_and_direct_capability(self):
        self.launch()
        self.profiles.main_app_enabled = False
        response = self.client.get("/api/friends", headers=signed(GUEST))
        self.assertEqual(response.status_code, 200)
        self.assertIs(response.json()["direct"], False)
        self.assertTrue(self.members.allowed(GUEST))
        self.profiles.main_app_enabled = True
        result = self.client.get("/api/friends", headers=signed(OTHER, "friend_ABCDEFGH23456789"))
        self.assertEqual(result.status_code, 200)
        self.assertIs(result.json()["direct"], True)
        self.assertTrue(self.members.allowed(OTHER))
        self.assertFalse(self.members.allowed(HOST))

    def test_first_preview_does_not_claim_code_set_alias_or_send_notification(self):
        self.launch()
        self.members.register(HOST)
        issue = self.client.post("/api/friends", headers=signed(HOST),
                                 json={"action": "issue", "alias": "Север"}).json()
        self.assertIs(issue["direct"], True)
        code = issue["code"].replace("-", "")
        for uid, start in ((GUEST, "friend_" + code), (OTHER, None)):
            with self.subTest(start=start):
                response = self.client.post("/api/friends", headers=signed(uid, start),
                                            json={"action": "preview", "code": code})
                self.assertEqual(response.status_code, 200)
                result = response.json()
                self.assertTrue(self.members.allowed(uid))
                self.assertIs(result["direct"], True)
                self.assertEqual(result["preview"]["alias"], "Север")
                self.assertIsNone(result["alias"])
                self.assertFalse(result["friends"] or result["incoming"] or result["outgoing"])
                for private in (str(HOST), str(uid), "Private", "unshared_handle"):
                    self.assertNotIn(private, response.text)
        owner = self.client.get("/api/friends", headers=signed(HOST)).json()
        self.assertEqual(owner["invite"], issue["invite"])
        self.assertFalse(owner["friends"] or owner["incoming"])
        self.assertTrue(self.profiles.friend_requests.empty())
        self.assertFalse(self.profiles.open)
        self.assertFalse((self.root / "profiles").exists())

    def test_untrusted_or_expired_launch_never_registers(self):
        self.launch()
        start = "friend_ABCDEFGH23456789"
        endpoints = (("GET", "/api/today", None), ("GET", "/api/friends", None),
                     ("POST", "/api/friends", {"action": "preview", "code": start[7:]}))
        for method, url, body in endpoints:
            for headers in ({}, signed(GUEST, age=3601), signed(GUEST, start, age=-120),
                            signed(GUEST, start, replace_uid=OTHER)):
                with self.subTest(method=method, url=url):
                    response = self.client.request(method, url, headers=headers, json=body)
                    self.assertEqual(response.status_code, 401)
        self.assertFalse(self.members.allowed(GUEST) or self.members.allowed(OTHER))
        self.assertTrue(self.profiles.friend_requests.empty())

    def test_private_invites_remain_required_even_with_start_param(self):
        self.launch(public=False)
        headers = signed(GUEST, "friend_ABCDEFGH23456789")
        self.assertEqual(self.client.get("/api/today", headers=headers).status_code, 403)
        self.assertEqual(self.client.get("/api/friends", headers=headers).status_code, 403)
        self.assertEqual(self.client.post("/api/friends", headers=headers, json={
            "action": "preview", "code": "ABCDEFGH23456789"}).status_code, 403)
        self.assertFalse(self.members.allowed(GUEST))
        self.members.register(HOST)
        result = self.client.get("/api/friends", headers=signed(HOST))
        self.assertEqual(result.status_code, 200)
        self.assertIs(result.json()["direct"], False)
