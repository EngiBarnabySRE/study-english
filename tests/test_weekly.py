import asyncio
import sqlite3
import tempfile
import unittest
from datetime import datetime, timedelta
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch

from aiogram.exceptions import TelegramForbiddenError, TelegramRetryAfter
from aiogram.methods import SendMessage
from aiogram.types import Chat, Message, Update, User

from service.introduction import WELCOME
from service.main import Settings
from service.telegram import WEEKLY_BATCH, init_weekly, serve_bot, subscribe, weekly_batch


SUNDAY = datetime(2026, 12, 20, 18)


class WeeklyReports(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.db = self.connect()
        self.store = SimpleNamespace(call=AsyncMock(return_value="Твоя неделя"))
        self.bot = SimpleNamespace(send_message=AsyncMock())

    def connect(self):
        db = sqlite3.connect(self.root / "reminders.sqlite", isolation_level=None)
        self.addCleanup(db.close)
        init_weekly(db)
        return db

    def profile(self, uid):
        folder = self.root / "profiles" / str(uid) / "vocabulary"
        folder.mkdir(parents=True)
        (folder / "collection.anki2").touch()

    async def batch(self, when=SUNDAY, db=None, allowed=lambda uid: True):
        return await weekly_batch(self.bot, self.store, db or self.db, self.root, allowed, lambda: when)

    async def test_no_implicit_consent_or_profile_creation(self):
        self.profile(10)
        self.assertEqual(await self.batch(), 0)
        subscribe(self.db, 12, True)
        subscribe(self.db, 13, True)
        self.profile(13)
        await self.batch(allowed=lambda uid: uid != 13)
        self.store.call.assert_not_awaited()
        self.bot.send_message.assert_not_awaited()
        self.assertFalse((self.root / "profiles" / "12").exists())

    async def test_sunday_window_restart_opt_out_and_reenable(self):
        self.profile(3)
        subscribe(self.db, 3, True)
        self.assertEqual(await self.batch(SUNDAY - timedelta(seconds=1)), 0)
        self.assertEqual(await self.batch(SUNDAY - timedelta(days=1)), 0)
        self.assertEqual(await self.batch(SUNDAY + timedelta(hours=6)), 0)
        await self.batch()
        other = self.connect()
        subscribe(other, 3, False)
        subscribe(other, 3, True)
        await self.batch(SUNDAY.replace(hour=23, minute=59), db=other)
        self.bot.send_message.assert_awaited_once()
        self.assertEqual(self.bot.send_message.await_args.args, (3, "Твоя неделя"))
        self.store.call.assert_awaited_once_with(3, "report")
        await self.batch(SUNDAY + timedelta(days=7), db=other)
        self.assertEqual(self.bot.send_message.await_count, 2)
        subscribe(other, 3, False)
        self.assertEqual(await self.batch(SUNDAY + timedelta(days=14)), 0)

    async def test_bounded_batches_concurrent_workers(self):
        for uid in range(1, WEEKLY_BATCH+3):
            self.profile(uid)
            subscribe(self.db, uid, True)

        async def slow_report(uid, action):
            await asyncio.sleep(0)
            return f"Week {uid}"

        self.store.call.side_effect = slow_report
        batches = await asyncio.gather(self.batch(), self.batch(db=self.connect()))
        self.assertTrue(all(0 < size <= WEEKLY_BATCH for size in batches))
        await self.batch()
        sent = [call.args for call in self.bot.send_message.await_args_list]
        self.assertCountEqual(sent, [(uid, f"Week {uid}") for uid in range(1, WEEKLY_BATCH+3)])

    async def test_cancels_in_flight_opt_out_and_checks_midnight(self):
        self.profile(8)
        subscribe(self.db, 8, True)

        async def opt_out(uid, action):
            subscribe(self.db, uid, False)
            return "Week"

        self.store.call.side_effect = opt_out
        await self.batch()
        self.bot.send_message.assert_not_awaited()
        subscribe(self.db, 8, True)
        now = SUNDAY + timedelta(days=7, hours=5, minutes=59)

        async def cross_midnight(uid, action):
            nonlocal now
            now += timedelta(minutes=1)
            return "Week"

        self.store.call.side_effect = cross_midnight
        await weekly_batch(self.bot, self.store, self.db, self.root, lambda uid: True, lambda: now)
        self.bot.send_message.assert_not_awaited()

    async def test_unavailable_profiles_and_ambiguous_timeout_do_not_block_others(self):
        for uid in range(1, 5):
            self.profile(uid)
            subscribe(self.db, uid, True)
        self.store.call.side_effect = [ValueError("missing"), "B", "C", "D"]
        method = SendMessage(chat_id=3, text="C")
        self.bot.send_message.side_effect = [
            TimeoutError(), TelegramForbiddenError(method, "blocked"), None]
        with self.assertLogs("service.telegram", level="WARNING"):
            await self.batch()
        self.assertEqual(await self.batch(), 0)
        self.assertEqual(self.bot.send_message.await_args.args, (4, "D"))
        self.assertEqual(self.db.execute("select enabled from weekly where uid=3").fetchone(), (0,))

    async def test_retry_after_does_not_discard_rejected_report(self):
        self.profile(7)
        subscribe(self.db, 7, True)
        method = SendMessage(chat_id=7, text="Week")
        self.bot.send_message.side_effect = [TelegramRetryAfter(method, "limited", 45), None]
        with self.assertRaises(TelegramRetryAfter):
            await self.batch()
        self.assertEqual(await self.batch(), 1)
        self.assertEqual(await self.batch(), 0)

    async def test_private_commands_require_explicit_opt_in(self):
        self.profile(7)
        cfg = Settings(self.root, "1:fake", "https://example.org", frozenset({7, 8}))

        async def polling(dp, bot, **kwargs):
            async def send(text, uid=7, chat=7, kind="private"):
                msg = Message(message_id=1, date=SUNDAY, chat=Chat(id=chat, type=kind),
                              from_user=User(id=uid, first_name="Test", is_bot=False), text=text)
                sends.reset_mock()
                await dp.feed_update(bot, Update(update_id=1, message=msg))
                return sends.await_args.args[0].text if sends.await_count else ""

            self.assertIn("выключены", await send("/weekly"))
            await send("/weekly on", chat=-10, kind="group")
            await send("/weekly on", chat=8)
            await send("/weekly on", uid=9, chat=9)
            await send("/weekly yes")
            self.assertIn("/study", await send("/week", uid=8, chat=8))
            self.store.call.assert_not_awaited()
            manual = await send("/week")
            self.assertIn("Твоя неделя", manual)
            self.assertIn("разовый отчёт", manual)
            self.assertFalse(self.db.execute("select 1 from weekly where enabled=1").fetchone())
            self.assertIn("18:00", await send("/weekly on"))
            self.assertIn("включены", await send("/weekly"))
            await send("/silent")
            self.assertEqual(self.db.execute("select uid from weekly where enabled=1").fetchall(), [(7,)])
            self.assertIn("отключены", await send("/weekly off"))
            self.assertIn("выключены", await send("/weekly"))
            self.assertIn("/weekly on", await send("/help"))

        with patch("aiogram.Bot.get_webhook_info", AsyncMock(return_value=SimpleNamespace(url=""))), \
             patch("aiogram.Bot.set_chat_menu_button", AsyncMock()), \
             patch("aiogram.Bot.set_my_commands", AsyncMock()) as commands, \
             patch("aiogram.Bot.__call__", AsyncMock()) as sends, \
             patch("aiogram.Dispatcher.start_polling", polling):
            await serve_bot(cfg, self.store)
        names = {c.command for c in commands.await_args.kwargs["commands"]}
        self.assertTrue({"week", "weekly"}.issubset(names))
        self.assertLess(len(WELCOME.format(daily=100)), 1030)
        self.assertIn("Сегодня", WELCOME)
