"""Cheat sheets of the course in the app and in the chat, and what is left of the short lessons."""
import asyncio
from collections import Counter
from html.parser import HTMLParser
from pathlib import Path
import sqlite3
import tempfile
import unittest

from fastapi.testclient import TestClient

from service import coursebook
from service.grammar import Grammar, StalePractice
from service.grammar_chat import rich, sheet_screen
from service.main import Profiles, Settings, create
from service.reader_pool import PATTERNS

API = "/api/grammar"
FORMER = """
    create table grammar_log(id text primary key, lesson text, mode text, correct integer);
    insert into grammar_log values ('1','present_simple','write',1), ('2','passive_voice','review',1),
        ('3','past_simple','write',0), ('4','much_many','choice',1);
"""


class Tags(HTMLParser):
    """Telegram refuses a message with an unknown or unclosed tag."""
    def __init__(self):
        super().__init__()
        self.open = []

    def handle_starttag(self, tag, attrs):
        assert tag in ("b", "i") and not attrs and tag not in self.open, (tag, self.open)
        self.open.append(tag)

    def handle_endtag(self, tag):
        assert self.open.pop() == tag


class SheetTest(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.cfg = Settings(Path(tmp.name), "", "", frozenset(), demo=True)

    def test_every_lesson_has_a_sheet_with_forms_steps_and_phrases(self):
        with TestClient(create(self.cfg)) as client:
            for key, item in coursebook.PLAN.items():
                with self.subTest(key=key):
                    sheet = client.post(API, json={"action": "sheet", "key": key}).json()["sheet"]
                    self.assertEqual([s["title"] for s in sheet["sections"]],
                                     ["Сводная карта", "Алгоритм", "Прогон по алгоритму"])
                    self.assertTrue(any("rows" in b for b in sheet["sections"][0]["blocks"] if isinstance(b, dict)))
                    self.assertTrue(any("steps" in b for b in sheet["sections"][1]["blocks"] if isinstance(b, dict)))
                    self.assertEqual((sheet["key"], sheet["title"], sheet["unit"]), (key, item["title"], item["unit"]))
            self.assertEqual(client.post(API, json={"action": "sheet", "key": "present_simple"}).status_code, 422)

    def test_requires_login(self):
        (self.cfg.root / "seed.apkg").touch()
        with TestClient(create(Settings(self.cfg.root, "", "https://example.org", frozenset()))) as client:
            self.assertEqual(client.get(API).status_code, 401)
            for action in ("sheet", "lesson", "quiz"):
                self.assertEqual(client.post(API, json={"action": action, "key": "A101"}).status_code, 401)
            self.assertFalse((self.cfg.root / "profiles").exists())

    def test_units_and_topics_of_the_short_lessons(self):
        self.assertEqual(len(coursebook.BLOCKS), 21)
        self.assertEqual(sum(coursebook.BLOCKS.values(), []), list(coursebook.PLAN))
        self.assertTrue(all(len(keys) == 5 for keys in coursebook.BLOCKS.values()))
        self.assertEqual(len(coursebook.SHORT), 20)
        for name, keys in coursebook.SHORT.items():
            self.assertTrue(keys and set(keys) <= set(coursebook.PLAN), name)
        self.assertEqual(set(PATTERNS), set(coursebook.SHORT))

    def test_passed_short_lessons_stay_marked(self):
        db = sqlite3.connect(":memory:")
        self.addCleanup(db.close)
        self.assertFalse(any(item["short"] for item in Grammar(db)()["lessons"]))
        db.executescript(FORMER)
        before = db.execute("select * from grammar_log").fetchall()
        marked = [item["code"] for item in Grammar(db)()["lessons"] if item["short"]]
        self.assertEqual(marked, ["A106", "B106"])
        self.assertEqual(Grammar(db)()["solved"], 0)
        self.assertEqual(db.execute("select * from grammar_log").fetchall(), before)

    def test_reading_follows_the_lessons_in_progress(self):
        db = sqlite3.connect(":memory:")
        self.addCleanup(db.close)
        grammar = Grammar(db)
        self.assertEqual(grammar.focus("2027-02-01"), set())
        grammar("lesson", "B106")
        self.assertEqual(grammar.focus("2027-02-01"), {"passive_voice"})
        grammar("lesson", "A101")
        self.assertEqual(grammar.focus("2027-02-01"), {"passive_voice", "be_present"})

    async def test_chat_shows_every_sheet(self):
        store = Profiles(self.cfg)
        self.addAsyncCleanup(store.close)
        seen = Counter()

        async def screen(data):
            page = await sheet_screen(store, 1, data)
            self.assertLessEqual(len(page["text"]), 4096)
            tags = Tags()
            tags.feed(page["text"])
            self.assertEqual(tags.open, [])
            self.assertNotRegex(page["text"], r"`|\*\*|\[|\]")
            buttons = [b for row in page["reply_markup"].inline_keyboard for b in row]
            for b in buttons:
                self.assertTrue(b.callback_data.startswith("g:"))
                self.assertLessEqual(len(b.callback_data.encode()), 64)
            return page["text"], [b.callback_data for b in buttons]

        for level in coursebook.LEVELS:
            _, blocks = await screen("g:level:" + level)
            for block in (b for b in blocks if b.startswith("g:block:")):
                _, sheets = await screen(block)
                self.assertEqual(sheets[-1], "g:level:" + level)
                for data in sheets[:-1]:
                    with self.subTest(data=data):
                        text, back = await screen(data)
                        self.assertEqual(back, [block])
                        self.assertIn("Алгоритм", text)
                        seen[data.rpartition(":")[2]] += 1
        self.assertEqual(seen, Counter(list(coursebook.PLAN)))
        for old in ("g:level:C1", "g:block:A1", "g:sheet:nope", "g:start:be_present", "g:info:be_present",
                    "g:sheet", "g:sheet:A101:1"):
            with self.subTest(old=old), self.assertRaises(StalePractice):
                await sheet_screen(store, 1, old)

    async def test_chat_opens_the_level_of_the_learner(self):
        with TestClient(create(self.cfg)) as client:
            store = client.app.state.profiles
            self.assertIn("A1", (await sheet_screen(store, 1))["text"])
            await asyncio.to_thread(client.post, API, json={"action": "lesson", "key": "B106"})
            self.assertIn("грамматике · B1", (await sheet_screen(store, 1))["text"])
            self.assertIn("грамматике · A1", (await sheet_screen(store, 2))["text"])

    def test_chat_escapes_text(self):
        self.assertEqual(rich("a < b & `I [am]` **не**"), "a &lt; b &amp; <i>I <b>am</b></i> <b>не</b>")


if __name__ == "__main__":
    unittest.main()
