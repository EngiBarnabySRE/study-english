import tempfile
import unittest
from datetime import datetime
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch

from aiogram.types import CallbackQuery, Chat, Message, Update, User

from service.cards import Conflict
from service.library import CATALOG
from service.main import Settings, Profiles
from service.telegram import choose_set, serve_bot, set_list


class ChatChoiceTest(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.state = {"needs_choice": True, "version": "f" * 32, "active": "all",
                      "deck": "English", "counts": [1, 0, 0], "undo": False,
                      "card": {"front": "A <b>word</b>."}}
        self.groups = [{"key": "all", "count": 200},
                       {"key": "cafe", "name": "В кафе", "section": "situations",
                        "count": 15, "mine": False},
                       {"key": "p1", "name": "Пустой", "count": 0, "mine": True},
                       {"key": "p2", "name": "Мои <слова>", "count": 2, "mine": True}]
        self.groups.extend({"key": f"t{i}", "name": f"Тема {i}", "section": "topics",
                            "count": 10, "mine": False} for i in range(1, 25))
        self.store = SimpleNamespace(call=AsyncMock(side_effect=self.call))

    async def call(self, uid, action, *args):
        self.assertEqual(uid, 7)
        if action == "browse":
            return {"groups": self.groups}
        if action == "view":
            return self.state.copy()
        self.assertEqual(args[0], self.state["version"])
        self.state["version"] = f"{self.store.call.await_count:032x}"
        if action == "limit":
            self.state["daily"] = args[1]
            return self.state.copy()
        self.assertEqual((action, args[1]), ("edit_set", "study"))
        group = next(item for item in self.groups if item["key"] == args[2])
        self.state.update(active=args[2], deck=group.get("name", "English"), needs_choice=False)
        return {"key": args[2], "state": self.state.copy()}

    def buttons(self, markup):
        data = {btn.text: btn.callback_data for row in markup.inline_keyboard for btn in row}
        for value in data.values():
            self.assertLessEqual(len(value.encode()), 64)
        return data

    async def simulate(self, scenario, url="https://example.org/"):
        async def polling(dp, bot, **kwargs):
            async def send(command, chat=7, kind="private"):
                uid = User(id=7, first_name="A", is_bot=False)
                msg = Message(message_id=1, date=datetime.now(), chat=Chat(id=chat, type=kind),
                              from_user=uid, text=command)
                if command.startswith("/"):
                    update = Update(update_id=1, message=msg)
                else:
                    query = CallbackQuery(id="1", from_user=uid, message=msg,
                                          chat_instance="1", data=command)
                    update = Update(update_id=1, callback_query=query)
                sends.reset_mock()
                await dp.feed_update(bot, update)
                return sends.await_args.args[0] if sends.await_count else None
            await scenario(send)

        with tempfile.TemporaryDirectory() as tmp, \
             patch("aiogram.Bot.get_webhook_info", AsyncMock(return_value=SimpleNamespace(url=""))), \
             patch("aiogram.Bot.set_chat_menu_button", AsyncMock()), \
             patch("aiogram.Bot.__call__", AsyncMock()) as sends, \
             patch("aiogram.Dispatcher.start_polling", polling):
            await serve_bot(Settings(Path(tmp), "1:fake", url, frozenset({7})), self.store)

    async def test_first_study_paging_then_return_to_all(self):
        async def scenario(send):
            first = await send("/study")
            self.assertNotIn("word", first.text)
            modes = self.buttons(first.reply_markup)
            self.assertEqual(set(modes), {"Основная колода", "Выбрать набор"})
            situations = await send(modes["Выбрать набор"])
            tabs = self.buttons(situations.reply_markup)
            self.assertIn("В кафе · 15", tabs)
            page = await send(tabs["Темы"])
            for _ in range(3):
                page = await send(self.buttons(page.reply_markup)["Дальше →"])
            self.assertIn("4 из 4", page.text)
            topic = self.buttons(page.reply_markup)["Тема 24 · 10"]
            card = await send(topic)
            self.assertIn("Тема 24", card.text)
            self.assertIn("Показать ответ", self.buttons(card.reply_markup))
            self.assertEqual((await send("/study")).text, card.text)
            self.assertIn("/sets", (await send(modes["Основная колода"])).text)
            self.assertEqual(self.state["active"], "t24")
            again = await send("/sets")
            self.assertIn("Тема 24", again.text)
            full = await send(self.buttons(again.reply_markup)["Основная колода"])
            self.assertIn("word", full.text)
            self.assertEqual(self.state["active"], "all")

        await self.simulate(scenario)

    async def test_chat_only_start_limit_private_sets_and_access(self):
        async def scenario(send):
            self.assertIsNone(await send("/sets", chat=-10, kind="group"))
            first = self.buttons((await send("/start")).reply_markup)
            old = first["Выбрать набор"]
            count = self.store.call.await_count
            self.assertIn("Нет доступа", (await send(old, chat=8)).text)
            self.assertEqual(count, self.store.call.await_count)
            limit = await send("/limit 8")
            self.assertIn("/sets", (await send(old)).text)
            fresh = self.buttons(limit.reply_markup)["Выбрать набор"]
            tabs = self.buttons((await send(fresh)).reply_markup)
            mine = self.buttons((await send(tabs["Мои наборы"])).reply_markup)
            self.assertNotIn("Пустой · 0", mine)
            card = await send(mine["Мои <слова> · 2"])
            self.assertIn("Мои &lt;слова&gt;", card.text)
            self.assertEqual(self.state["daily"], 8)

        await self.simulate(scenario, url="")

    async def test_empty_list_and_invalid_page(self):
        empty = set_list(self.state, self.groups[:1])
        self.assertIn("Основная колода", self.buttons(empty["reply_markup"]))
        with self.assertRaises(Conflict):
            await choose_set(self.store, 7, "s:" + self.state["version"] + ":@topics:99")

    async def test_grammar_dispatch(self):
        async def scenario(send):
            menu = await send("/grammar")
            self.assertIn("Шпаргалки", menu.text)
            button = menu.reply_markup.inline_keyboard[1][0].callback_data
            self.assertIn("Нет доступа", (await send(button, chat=8)).text)
            block = await send(button)
            sheet = await send(block.reply_markup.inline_keyboard[0][0].callback_data)
            self.assertIn("<b>Алгоритм</b>", sheet.text)
            self.assertIn("← К темам", self.buttons(sheet.reply_markup))
            # Buttons of the short lessons may still hang in an old message.
            self.assertIn("/grammar", (await send("g:start:be_present")).text)
        with tempfile.TemporaryDirectory() as root:
            self.store = Profiles(Settings(Path(root), "", "", frozenset(), demo=True))
            try:
                await self.simulate(scenario)
            finally:
                await self.store.close()

    def test_real_catalog_callback_sizes(self):
        groups = [dict(item, count=1, mine=False) for item in CATALOG["topics"]]
        for group in groups:
            listing = set_list(self.state, [group])
            self.buttons(listing["reply_markup"])
