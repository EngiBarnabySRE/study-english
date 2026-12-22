"""Private chat controls for extending today's queue, without a live bot."""
import unittest
from types import SimpleNamespace
from unittest.mock import AsyncMock, call

from service.cards import Conflict
from service.chat import click, render


class ExtraChatTest(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.done = dict(version="a" * 32, card=None, counts=[0, 0, 0], undo=True,
                         active="p2", deck="Мои <слова>", extra_options=[5, 10, 20],
                         week=[{"reviews": 12}])
        self.next = dict(self.done, version="b" * 32, counts=[5, 0, 0], undo=False,
                         card={"front": "A <b>word</b>."}, extra_options=[])

    def buttons(self, screen):
        rows = screen["reply_markup"].inline_keyboard
        return {b.text: b.callback_data for row in rows for b in row}

    async def test_offer_after_grade_and_open_first_new_card(self):
        store = SimpleNamespace(call=AsyncMock(side_effect=[self.next, self.done, self.done, self.next]))
        finished = await click(store, 7, f"v:{self.next['version']}:4")
        self.assertIn("Ответов сегодня — 12", finished["text"])
        self.assertIn("Мои &lt;слова&gt;", finished["text"])
        self.assertIn("Завтра", finished["text"])
        buttons = self.buttons(finished)
        self.assertEqual(list(buttons), ["+5", "+10", "+20", "Проверить очередь", "Отменить оценку"])
        self.assertTrue(all(len(data.encode()) <= 64 for data in buttons.values()))
        card = await click(store, 7, buttons["+5"])
        self.assertEqual(card, render(self.next))
        self.assertEqual(list(self.buttons(card)), ["Показать ответ"])
        self.assertEqual(store.call.await_args_list, [
            call(7, "view"), call(7, "grade", self.next["version"], 4),
            call(7, "view"), call(7, "extra", self.done["version"], 5)])

    def test_limited_options_and_no_more_words(self):
        for options in ([5, 8], [1], []):
            with self.subTest(options=options):
                done = render(dict(self.done, active="all", extra_options=options))
                self.assertEqual([k for k in self.buttons(done) if k.startswith("+")],
                                 [f"+{n}" for n in options])
                self.assertEqual("Взять ещё" in done["text"], bool(options))

    async def test_reject_unavailable_amount_stale_and_repeated_click(self):
        action = self.buttons(render(self.done))["+10"]
        for state in (dict(self.done, extra_options=[5, 8]), self.next,
                      dict(self.done, card=self.next["card"])):
            store = SimpleNamespace(call=AsyncMock(return_value=state))
            with self.assertRaises(Conflict):
                await click(store, 7, action)
            store.call.assert_awaited_once_with(7, "view")
