import asyncio
import tempfile
import unittest
from datetime import datetime
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock, call, patch

from aiogram.types import BotFullInfo, Chat, Message, Update, User

from service.telegram import serve_bot
from service.main import Profiles, Settings


URL = "https://example.org/app?source=bot"
CODE = "ABCDEFGH23456789"


class FriendBotTest(unittest.IsolatedAsyncioTestCase):
    async def test_only_a_committed_request_reaches_the_bot_queue(self):
        with tempfile.TemporaryDirectory() as tmp:
            cfg = Settings(Path(tmp), "1:fake", URL, frozenset({7, 8}))
            store = Profiles(cfg, loop=asyncio.get_running_loop())
            try:
                invitation = await store.call(7, "friends", {"action": "issue", "alias": "Sun"})
                code = invitation["code"]
                await store.call(8, "friends", {"action": "preview", "code": code})
                self.assertTrue(store.friend_requests.empty())
                request = dict(action="request", code=code, owner="Sun", alias="Moon",
                               consent=True, history=True)
                result = await store.call(8, "friends", request)
                event = await asyncio.wait_for(store.friend_requests.get(), timeout=2)
                self.assertEqual(event, (7, result["outgoing"][0]["ref"]))
                store.friend_requests.task_done()
                with self.assertRaises(ValueError):
                    await store.call(8, "friends", request)
                self.assertTrue(store.friend_requests.empty())
                self.assertFalse(store.open)
            finally:
                await store.close()

    def setUp(self):
        self.users = {7}
        self.queue = asyncio.Queue(maxsize=256)
        self.store = SimpleNamespace(call=AsyncMock(), friend_requests=self.queue)
        self.notify = AsyncMock()

    async def simulate(self, scenario, url=URL, *, public=False):
        async def polling(dp, bot, **kwargs):
            async def send(text, uid=7, chat=7, kind="private"):
                msg = Message(message_id=1, date=datetime.now(), chat=Chat(id=chat, type=kind),
                              from_user=User(id=uid, first_name="Test", is_bot=False), text=text)
                api.reset_mock()
                await dp.feed_update(bot, Update(update_id=1, message=msg))
                return api.await_args.args[0] if api.await_count else None
            await scenario(send)

        with tempfile.TemporaryDirectory() as tmp, \
             patch("aiogram.Bot.get_webhook_info", AsyncMock(return_value=SimpleNamespace(url=""))), \
             patch("aiogram.Bot.set_chat_menu_button", AsyncMock()), \
             patch("aiogram.Bot.set_my_commands", AsyncMock()) as menu, \
             patch("aiogram.Bot.__call__", AsyncMock()) as api, \
             patch("aiogram.Bot.send_message", self.notify), \
             patch("aiogram.Dispatcher.start_polling", polling):
            cfg = SimpleNamespace(root=Path(tmp), token="1:fake", url=url, users=self.users, public=public)
            await serve_bot(cfg, self.store)
        return {c.command for c in menu.await_args.kwargs["commands"]}

    async def test_live_main_app_flag_tracks_bot_identity_and_recovers(self):
        info = BotFullInfo.model_construct(id=1, is_bot=True, has_main_web_app=True)
        results = iter([info, TimeoutError("private details"), info,
                        info.model_copy(update={"id": 2}), info.model_copy(update={"is_bot": False}),
                        User(id=1, is_bot=True, first_name="Bot"), info.model_copy(update={"has_main_web_app": False}),
                        info])
        states = []
        polling = asyncio.Event()
        checked = asyncio.Event()
        stopped = asyncio.Event()

        async def get_me():
            await polling.wait()
            states.append(self.store.main_app_enabled)
            value = next(results, None)
            if value is None:
                checked.set()
                try:
                    await asyncio.Event().wait()
                finally:
                    stopped.set()
            if isinstance(value, Exception):
                raise value
            return value

        async def scenario(send):
            polling.set()
            await asyncio.wait_for(checked.wait(), timeout=2)
            self.assertTrue(self.store.main_app_enabled)

        with patch("aiogram.Bot.get_me", AsyncMock(side_effect=get_me)), \
             patch("service.telegram.MAIN_APP_REFRESH", 0.001), \
             self.assertLogs("service.telegram", level="WARNING") as logs:
            await asyncio.wait_for(self.simulate(scenario, public=True), timeout=5)
        self.assertEqual(states, [False, True, False, True, False, False, False, False, True])
        self.assertNotIn("private details", str(logs.output))
        self.assertTrue(stopped.is_set())
        self.assertFalse(self.store.main_app_enabled)

    async def test_main_app_check_requires_webapp_public_mode_and_writable_store(self):
        async def scenario(send):
            await asyncio.sleep(0)

        with patch("aiogram.Bot.get_me", AsyncMock()) as check:
            await self.simulate(scenario, public=False)
            await self.simulate(scenario, url="", public=True)
            self.store = object()
            await self.simulate(scenario, public=True)
            self.store = None
            await self.simulate(scenario, public=True)
            check.assert_not_awaited()

    async def test_command_and_preview_open_different_views_without_submitting(self):
        async def scenario(send):
            self.assertIn("/friends", (await send("/help")).text)
            for cmd in ("/friends", "/friends@study_bot"):
                msg = await send(cmd)
                self.assertIn("Друзья", msg.text)
                self.assertEqual(msg.reply_markup.inline_keyboard[0][0].web_app.url, URL+"#friends=1")
            invite = await send("/start friend_"+CODE)
            self.assertIn("приглашение", invite.text)
            self.assertIn("7 дней", invite.text)
            self.assertIn("оба", invite.text)
            self.assertIn("периоды", invite.text)
            self.assertNotIn(CODE, invite.text)
            self.assertEqual(invite.reply_markup.inline_keyboard[0][0].web_app.url, URL+"#friend="+CODE)
            self.assertIsNone(await send("/friends", chat=-7, kind="group"))
            self.assertIsNone(await send("/friends", chat=8))
            self.assertIsNone((await send("/friends", uid=8, chat=8)).reply_markup)

        self.assertIn("friends", await self.simulate(scenario, URL+"#old"))
        self.store.call.assert_not_awaited()
        self.notify.assert_not_awaited()

    async def test_without_web_app_no_entry_or_delivery(self):
        self.queue.put_nowait((7, "pending"))

        async def scenario(send):
            self.assertNotIn("/friends", (await send("/help")).text)
            self.assertIsNone((await send("/friends")).reply_markup)

        self.assertNotIn("friends", await self.simulate(scenario, ""))
        self.store.call.assert_not_awaited()
        self.notify.assert_not_awaited()
        self.assertEqual(self.queue.qsize(), 1)

    async def test_only_current_incoming_request_notifies_owner_without_identifiers(self):
        self.store.call.return_value = {
            "friends": [{"ref":"approved"}], "outgoing": [{"ref":"sent"}],
            "incoming": [{"ref":"private-reference", "alias":"PrivateName"}],
        }

        async def scenario(send):
            for event in [(8, "private-reference"), (7, "approved"), (7, "sent"),
                          (7, "withdrawn"), (7, "private-reference")]:
                self.queue.put_nowait(event)
            await asyncio.wait_for(self.queue.join(), 2)

        await self.simulate(scenario)
        self.assertEqual(self.store.call.await_args_list, [call(7, "friends")]*4)
        self.notify.assert_awaited_once()
        uid, text = self.notify.await_args.args
        self.assertEqual(uid, 7)
        self.assertIn("запрос", text)
        self.assertNotIn("private-reference", str(self.notify.await_args))
        self.assertNotIn("PrivateName", str(self.notify.await_args))
        button = self.notify.await_args.kwargs["reply_markup"].inline_keyboard[0][0]
        self.assertEqual(button.text, "Посмотреть запрос")
        self.assertEqual(button.web_app.url, URL+"#friends=1")
        self.assertIsNone(button.callback_data)

    async def test_access_revoked_during_lookup(self):
        async def lookup(uid, action):
            self.users.remove(uid)
            return {"incoming": [{"ref":"pending"}]}

        self.store.call.side_effect = lookup

        async def scenario(send):
            self.queue.put_nowait((7, "pending"))
            await asyncio.wait_for(self.queue.join(), 2)

        await self.simulate(scenario)
        self.store.call.assert_awaited_once_with(7, "friends")
        self.notify.assert_not_awaited()

    async def test_failures_are_isolated_and_not_logged_with_private_data(self):
        self.store.call.side_effect = [
            RuntimeError("PrivateName"), {"incoming": [{"ref":"first"}]},
            {"incoming": [{"ref":"second"}]},
        ]
        self.notify.side_effect = [TimeoutError(CODE), None]

        async def scenario(send):
            for ref in ("missing", "first", "second"):
                self.queue.put_nowait((7, ref))
            await asyncio.wait_for(self.queue.join(), 2)
            self.assertIn("/friends", (await send("/help")).text)

        with self.assertLogs("service.telegram", level="WARNING") as logs:
            await self.simulate(scenario)
        self.assertNotIn("PrivateName", str(logs.output))
        self.assertNotIn(CODE, str(logs.output))
        self.assertEqual(self.notify.await_count, 2)
        self.assertEqual(self.store.call.await_args_list, [call(7, "friends")]*3)

    async def test_shutdown_cancels_pending_lookup_and_finishes_queue_item(self):
        started = asyncio.Event()
        cancelled = asyncio.Event()

        async def lookup(uid, action):
            started.set()
            try:
                await asyncio.Event().wait()
            finally:
                cancelled.set()

        self.store.call.side_effect = lookup

        async def scenario(send):
            self.queue.put_nowait((7, "pending"))
            await asyncio.wait_for(started.wait(), 2)

        await self.simulate(scenario)
        self.assertTrue(cancelled.is_set())
        await asyncio.wait_for(self.queue.join(), 2)
        self.notify.assert_not_awaited()
