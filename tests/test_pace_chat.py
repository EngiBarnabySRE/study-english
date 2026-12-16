import tempfile
import unittest
from datetime import datetime
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock, call, patch

from aiogram.types import Chat, Message, Update, User

from service.cards import Conflict
from service.telegram import pace_command, serve_bot


def profile():
    return {
        "version": "f" * 32, "daily": 7, "needs_choice": True, "active": "all",
        "pace": {
            "mode": "custom", "suggested": 3, "reason": "Дай себе время на повторы.",
            "accuracy": 87.5, "reviews": 48, "overdue": 12, "due": 29,
            "auto": False, "personal": True, "retention": 91,
            "status": "Твои параметры готовы.", "progress": 64,
            "threshold": 100, "last": "2026-12-01",
        },
    }


class PaceChatTest(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.state = profile()
        self.store = SimpleNamespace(call=AsyncMock(side_effect=self.apply))

    async def apply(self, uid, action, *args):
        self.assertEqual(uid, 7)
        if action == "view":
            return self.state
        version, *settings = args
        self.assertEqual(version, self.state["version"])
        if action == "limit":
            mode, number, auto = "custom", settings[0], self.state["pace"]["auto"]
        else:
            self.assertEqual(action, "set_pace")
            mode, number, auto = settings
        self.state = {**self.state, "version": f"{self.store.call.await_count:032x}",
                      "daily": number, "pace": {**self.state["pace"], "mode": mode, "auto": auto}}
        return self.state

    async def simulate(self, scenario):
        async def polling(dp, bot, **kwargs):
            async def send(text, uid=7, chat=7, kind="private"):
                msg = Message(message_id=1, date=datetime.now(), chat=Chat(id=chat, type=kind),
                              from_user=User(id=uid, first_name="Test", is_bot=False), text=text)
                sends.reset_mock()
                await dp.feed_update(bot, Update(update_id=1, message=msg))
                return sends.await_args.args[0].text if sends.await_count else ""
            await scenario(send)

        with tempfile.TemporaryDirectory() as tmp, \
             patch("aiogram.Bot.get_webhook_info", AsyncMock(return_value=SimpleNamespace(url=""))), \
             patch("aiogram.Bot.set_chat_menu_button", AsyncMock()), \
             patch("aiogram.Bot.set_my_commands", AsyncMock()) as menu, \
             patch("aiogram.Bot.__call__", AsyncMock()) as sends, \
             patch("aiogram.Dispatcher.start_polling", polling):
            cfg = SimpleNamespace(root=Path(tmp), token="1:fake", url="", users={7}, public=False)
            await serve_bot(cfg, self.store)
        self.assertTrue({"pace", "limit"} <= {c.command for c in menu.await_args.kwargs["commands"]})

    async def test_private_report_and_suggestion_are_read_only(self):
        async def scenario(send):
            self.assertFalse(await send("/pace auto", chat=-5, kind="group"))
            self.assertFalse(await send("/pace calm", chat=9))
            self.assertNotIn("FSRS", await send("/pace", uid=9, chat=9))
            help_text = await send("/help")
            self.assertIn("/pace", help_text)
            self.assertIn("/limit", help_text)
            self.store.call.assert_not_awaited()
            text = await send("/pace")
            for fragment in ("Свой", "день — 7", "14 дней — 48", "87.5%", "29", "12",
                             "Дай себе время", "/limit 3", "91%", "личные", "выключена",
                             "Твои параметры готовы.", "2026-12-01",
                             "/pace calm", "/pace standard", "/pace intensive",
                             "/pace auto", "/pace manual", "/limit 0"):
                self.assertIn(fragment, text)
            self.store.call.assert_awaited_once_with(7, "view")
            self.assertEqual(self.state, profile())

        await self.simulate(scenario)

    async def test_commands_preserve_the_other_setting_and_keep_custom_zero(self):
        async def scenario(send):
            for command, mode, number, auto in (
                ("/pace auto", "custom", 7, True),
                ("/pace calm", "calm", 3, True),
                ("/pace manual", "calm", 3, False),
                ("/pace@demo_bot STANDARD", "standard", 5, False),
                ("/pace intensive", "intensive", 10, False),
                ("/limit 0", "custom", 0, False),
                ("/pace auto", "custom", 0, True),
                ("/limit 100", "custom", 100, True),
                ("/pace manual", "custom", 100, False),
            ):
                with self.subTest(command=command):
                    version = self.state["version"]
                    text = await send(command)
                    if command.startswith("/limit"):
                        expected = call(7, "limit", version, number)
                        self.assertIn("/sets", text)
                    else:
                        expected = call(7, "set_pace", version, mode, number, auto)
                        self.assertIn(f"день — {number}", text)
                        self.assertIn("включена" if auto else "выключена", text)
                        self.assertEqual("64 из 100" in text, auto)
                        self.assertEqual("отправь <code>/limit 3" in text, number != 3)
                    self.assertEqual(self.store.call.await_args_list[-2:], [call(7, "view"), expected])

        await self.simulate(scenario)

    async def test_invalid_commands_do_not_change_settings(self):
        async def scenario(send):
            for command in ("/pace custom", "/pace 3", "/pace manual 5", "/pace auto calm",
                            "/limit -1", "/limit 101", "/limit 2.5", "/limit"):
                self.assertIn("/limit", await send(command))
            self.store.call.assert_not_awaited()

        await self.simulate(scenario)

    async def test_new_profile_missing_accuracy_and_escaped_text(self):
        self.state["pace"].update(accuracy=None, personal=False, reviews=0, last=None,
                                  reason="Мало данных < 10", status="A & B")
        text = await pace_command(self.store, 7, "")
        self.assertIn("стандартные", text)
        self.assertIn("Мало данных &lt; 10", text)
        self.assertIn("A &amp; B", text)
        self.assertNotIn("None", text)
        self.assertNotIn("Удалось вспомнить", text)
        self.state["pace"]["accuracy"] = 0
        self.assertIn("Удалось вспомнить — 0%", await pace_command(self.store, 7, ""))

    async def test_stale_version_no_retry(self):
        self.store.call.side_effect = [self.state, Conflict()]
        text = await pace_command(self.store, 7, "auto")
        self.assertIn("/pace", text)
        self.assertNotIn("сохранены", text)
        self.assertEqual(self.store.call.await_count, 2)
