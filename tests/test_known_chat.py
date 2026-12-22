"""Known cards in private chat, without a Telegram connection."""
from datetime import datetime
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
from unittest import IsolatedAsyncioTestCase
from unittest.mock import AsyncMock, call, patch

from aiogram.types import Chat, Message, Update, User

from service.cards import Conflict
from service.chat import KNOWN_PAGE, click, known_list, render
from service.main import Settings
from service.telegram import serve_bot


class KnownChatTest(IsolatedAsyncioTestCase):
    def setUp(self):
        self.state = dict(version="a"*32, card=dict(id=71, front="A <b>word</b>.", back="слово",
                          review=False, intervals=["1m","5m","10m","6d"]), daily=5,
                          counts=[1,0,0], known_count=0, known_undo=None, undo=False, seen=2,
                          week=[{"reviews":3}], total=24)
        self.store = SimpleNamespace(call=AsyncMock())

    def buttons(self, view):
        keys = {b.text: b.callback_data for row in view["reply_markup"].inline_keyboard for b in row}
        self.assertTrue(all(len(item.encode()) <= 64 for item in keys.values()))
        return keys

    async def test_open_known_list_before_drawing_first_card_after_restart(self):
        from contextlib import closing
        from service.cards import Vocabulary

        async def dispatch(uid, method, *args):
            return getattr(v, method)(*args)

        with TemporaryDirectory() as root:
            path = Path(root) / "learner"
            with closing(Vocabulary(path, limit=1)) as v:
                state = v.edit_set(v.view()["version"], "study", "all")["state"]
                cid = state["card"]["id"]
                v.mark_known(state["version"])
            store = SimpleNamespace(call=dispatch)
            with closing(Vocabulary(path)) as v:
                buttons = self.buttons(await known_list(store, 7))
                current = await click(store, 7, buttons["К карточкам"])
                self.assertIn("Уже знаю", self.buttons(current))
                self.assertNotEqual(v.view()["card"]["id"], cid)
            with closing(Vocabulary(path)) as v:
                buttons = self.buttons(await known_list(store, 7))
                restore = next(data for title,data in buttons.items() if title.startswith("↩"))
                await click(store, 7, restore)
                self.assertEqual(v.view()["card"]["id"], cid)

    async def test_new_only_and_undo_after_last_available_card(self):
        first = render(self.state)
        keys = self.buttons(first)
        self.assertEqual(list(keys), ["Показать ответ","Уже знаю"])
        self.assertIn("Уже знаю", self.buttons(render(self.state,"full")))
        done = dict(self.state, card=None, counts=[0,0,0], version="b"*32, known_count=1,
                    known_undo={"id":71,"word":"word <&>"})
        self.store.call.side_effect = [self.state, done, done, self.state]
        result = await click(self.store, 7, keys["Уже знаю"])
        self.assertIn("word &lt;&amp;&gt;", result["text"])
        self.assertIn("/known", result["text"])
        undo = self.buttons(result)["Отменить отметку"]
        self.assertEqual(await click(self.store, 7, undo), first)
        self.assertEqual(self.store.call.await_args_list, [
            call(7, "view"), call(7, "mark_known", self.state["version"]),
            call(7, "view"), call(7, "restore_known", done["version"], 71)])

    async def test_reject_review_and_outdated_controls(self):
        review = dict(self.state, card=dict(self.state["card"], review=True))
        for face in ("front","full"):
            self.assertNotIn("Уже знаю", self.buttons(render(review, face)))
        for state, action in [(review,"known"), (dict(self.state,version="b"*32),"known"),
                              (self.state,"unmark")]:
            self.store.call.return_value = state
            self.store.call.reset_mock()
            with self.assertRaises(Conflict):
                await click(self.store,7,"v:"+self.state["version"]+":"+action)
            self.store.call.assert_awaited_once_with(7,"view")

    async def test_pages_and_return_from_last_page(self):
        items = [dict(id=2**63-1-i,word=f"item{i}",meaning="смысл",front="Use this word.")
                 for i in range(KNOWN_PAGE + 1)]
        first = dict(version="a"*32,total=len(items),results=items)
        last = dict(first,results=items[KNOWN_PAGE:])
        restored = dict(self.state, version="b"*32,known_count=KNOWN_PAGE)
        self.store.call.side_effect = [first, last, last, restored,
                                       dict(version="b"*32,total=KNOWN_PAGE,results=items[:-1])]
        page = await known_list(self.store,7)
        self.assertNotIn(items[-1]["word"],page["text"])
        page = await click(self.store,7,self.buttons(page)["Дальше →"])
        self.assertIn("2 из 2",page["text"])
        self.assertIn("← Назад",self.buttons(page))
        restore = next(v for k,v in self.buttons(page).items() if k.startswith("↩"))
        back = await click(self.store,7,restore)
        self.assertIn("вернулась в обучение",back["text"])
        self.assertIn("item0",back["text"])
        self.assertNotIn("Дальше →",self.buttons(back))
        self.store.call.assert_any_await(7,"restore_known","a"*32,items[-1]["id"])
        self.store.call.assert_awaited_with(7,"browse","known","",0)
        for stale in [dict(last,version="c"*32),dict(last,results=[])]:
            self.store.call.reset_mock(side_effect=True)
            self.store.call.return_value = stale
            with self.assertRaises(Conflict):
                await click(self.store,7,restore)
            self.store.call.assert_awaited_once_with(7,"browse","known","",KNOWN_PAGE)

    async def test_commands_help_stats_and_empty_list(self):
        async def polling(dp,bot,**kwargs):
            async def send(cmd):
                msg = Message(message_id=1,date=datetime.now(),chat=Chat(id=7,type="private"),
                              from_user=User(id=7,first_name="A",is_bot=False),text=cmd)
                await dp.feed_update(bot,Update(update_id=1,message=msg))
                return messages.await_args.args[0].text
            self.store.call.side_effect = [dict(version="a"*32,results=[],total=0),
                                           dict(self.state,known_count=4)]
            self.assertIn("Список пуст",await send("/known"))
            stats = await send("/stats")
            self.assertIn("Начато карточек — 2 из 24",stats)
            self.assertIn("Уже знаю — 4",stats)
            self.assertIn("/known",await send("/help"))
            self.assertIn("known",[c.command for c in commands.await_args.kwargs["commands"]])

        with TemporaryDirectory() as tmp, \
             patch("aiogram.Bot.get_webhook_info", AsyncMock(return_value=SimpleNamespace(url=""))), \
             patch("aiogram.Bot.set_chat_menu_button",AsyncMock()), \
             patch("aiogram.Bot.set_my_commands",AsyncMock()) as commands, \
             patch("aiogram.Bot.__call__",AsyncMock()) as messages, \
             patch("aiogram.Dispatcher.start_polling",polling):
            await serve_bot(Settings(Path(tmp),"1:fake","",frozenset({7})),self.store)
