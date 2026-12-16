import asyncio
import tempfile
import unittest
from pathlib import Path

from fastapi.testclient import TestClient

from service.grammar import LESSONS, StalePractice
from service.grammar_chat import LEVELS, practice_screen
from service.main import Profiles, Settings, create


API = "/api/grammar"
LESSON_FIELDS = ("title", "rule", "example", "translation", "contrast", "contrastTranslation", "check")


class GrammarTest(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.cfg = Settings(Path(tmp.name), "", "", frozenset(), demo=True)

    def test_lesson_content(self):
        self.assertEqual({lesson["level"] for lesson in LESSONS}, set(LEVELS))
        self.assertEqual(len({lesson["key"] for lesson in LESSONS}), len(LESSONS))
        ids = set()
        for lesson in LESSONS:
            with self.subTest(lesson=lesson["key"]):
                self.assertRegex(lesson["key"], r"^[a-z0-9_]{1,24}$")
                for field in LESSON_FIELDS:
                    self.assertTrue(lesson[field].strip())
                self.assertNotEqual(lesson["example"], lesson["contrast"])
                self.assertNotEqual(lesson["translation"], lesson["contrastTranslation"])
                tasks = lesson["tasks"]
                self.assertGreaterEqual(len(tasks), 4)
                self.assertEqual(len({t["prompt"] for t in tasks}), len(tasks))
                for task in tasks:
                    self.assertRegex(task["id"], r"^[a-z0-9_]+$")
                    self.assertNotIn(task["id"], ids)
                    ids.add(task["id"])
                    self.assertEqual(task["prompt"].count("___"), 1)
                    self.assertTrue(task["context"].strip() and task["why"].strip())
                    self.assertEqual(len(task["options"]), 3)
                    self.assertEqual(len({s.strip().casefold() for s in task["options"] if s.strip()}), 3)
                    self.assertIs(type(task["correct"]), int)
                    self.assertIn(task["correct"], range(3))

    def test_mini_app_receives_both_examples_without_exposing_tasks(self):
        with TestClient(create(self.cfg)) as client:
            lessons = client.get(API).json()["lessons"]
            self.assertEqual([item["key"] for item in lessons], [item["key"] for item in LESSONS])
            for item, lesson in zip(lessons, LESSONS):
                with self.subTest(key=lesson["key"]):
                    self.assertNotIn("tasks", item)
                    self.assertEqual(item["total"], len(lesson["tasks"]))
                    for field in LESSON_FIELDS:
                        self.assertEqual(item[field], lesson[field])

    def test_api_retries_after_other_tasks_and_resumes_after_restart(self):
        key = LESSONS[0]["key"]
        first, *others = LESSONS[0]["tasks"]

        def post(action, status=200, **kwargs):
            res = client.post(API, json={"action": action, "key": key, **kwargs})
            self.assertEqual(res.status_code, status, res.text)
            return res.json()

        def progress():
            lessons = client.get(API).json()["lessons"]
            self.assertTrue(all("tasks" not in item for item in lessons))
            return next(item for item in lessons if item["key"] == key)

        with TestClient(create(self.cfg)) as client:
            self.assertFalse(progress()["active"])
            question = post("start")
            self.assertNotIn("correct", question)
            self.assertNotIn("why", question)
            token = question["token"]
            post("next", 409, token=token)
            for invalid in (None, -1, 3, False, "1"):
                post("answer", 422, token=token, picked=invalid)
            self.assertEqual(post("start"), question)
            wrong = (first["correct"] + 1) % 3
            feedback = post("answer", token=token, picked=wrong)
            self.assertEqual(feedback["correct"], first["correct"])
            self.assertEqual(feedback["why"], first["why"])
            post("answer", 409, token=token, picked=wrong)
            post("answer", 409, token=feedback["token"], picked=first["correct"])
            self.assertEqual(progress()["solved"], 0)

        with TestClient(create(self.cfg)) as client:
            self.assertTrue(progress()["active"])
            self.assertEqual(post("start"), feedback)
            question = post("next", token=feedback["token"])
            post("next", 409, token=feedback["token"])
            self.assertEqual(question["left"], len(others) + 1)
            for task in [*others, first]:
                self.assertEqual(question["prompt"], task["prompt"])
                answer = post("answer", token=question["token"], picked=task["correct"])
                question = post("next", token=answer["token"])
            self.assertTrue(question["done"])
            self.assertEqual(question["errors"], 1)
            post("next", 409, token=answer["token"])

        with TestClient(create(self.cfg)) as client:
            self.assertFalse(progress()["active"])
            self.assertEqual(progress()["solved"], len(others) + 1)
            fresh = post("start")
            self.assertEqual(fresh["errors"], 0)
            self.assertIsNone(fresh["picked"])
            post("answer", 409, token=token, picked=first["correct"])

    def test_api_requires_login(self):
        (self.cfg.root / "seed.apkg").touch()
        cfg = Settings(self.cfg.root, "", "https://example.org", frozenset())
        with TestClient(create(cfg)) as client:
            self.assertEqual(client.get(API).status_code, 401)
            request = {"action": "start", "key": LESSONS[0]["key"]}
            self.assertEqual(client.post(API, json=request).status_code, 401)
            self.assertFalse((self.cfg.root / "profiles").exists())

    def test_grammar_keeps_anki_review_and_undo_available(self):
        with TestClient(create(self.cfg)) as client:
            url = "/api/vocabulary"
            old = client.get(url).json()
            review = client.post(url + "/answer", json={"rating": 3, "version": old["version"]}).json()
            self.assertTrue(review["undo"])
            lesson = LESSONS[-1]
            question = client.post(API, json={"action": "start", "key": lesson["key"]}).json()
            response = client.post(API, json={
                "action": "answer", "key": lesson["key"], "token": question["token"],
                "picked": lesson["tasks"][0]["correct"],
            })
            self.assertEqual(response.status_code, 200)
            self.assertEqual(client.get(url).json(), review)
            undone = client.post(url + "/undo", json={"version": review["version"]}).json()
            self.assertEqual(undone["card"]["id"], old["card"]["id"])
            self.assertEqual(undone["week"], old["week"])
            resumed = client.post(API, json={"action": "start", "key": lesson["key"]})
            self.assertEqual(resumed.json(), response.json())

    async def test_chat_and_mini_app_share_only_the_same_learners_grammar(self):
        key = LESSONS[0]["key"]
        first, second = LESSONS[0]["tasks"][:2]
        with TestClient(create(self.cfg)) as client:
            store = client.app.state.profiles
            vocab = (await asyncio.to_thread(client.get, "/api/vocabulary")).json()
            chat = await practice_screen(store, 1, "g:start:" + key)
            start = {"action": "start", "key": key}
            current = client.post(API, json=start).json()
            self.assertIn(current["prompt"], chat["text"])
            click = chat["reply_markup"].inline_keyboard[first["correct"]][0].callback_data
            await practice_screen(store, 2, "g:start:" + key)
            with self.assertRaises(StalePractice):
                await practice_screen(store, 2, click)
            await practice_screen(store, 1, click)
            with self.assertRaises(StalePractice):
                await practice_screen(store, 1, click)
            feedback = client.post(API, json=start).json()
            self.assertEqual(feedback["why"], first["why"])
            request = {"action": "next", "key": key, "token": feedback["token"]}
            self.assertEqual(client.post(API, json=request).json()["prompt"], second["prompt"])
            second_chat = await practice_screen(store, 1, "g:start:" + key)
            self.assertIn(second["prompt"], second_chat["text"])
            wrong = (second["correct"] + 1) % 3
            wrong_click = second_chat["reply_markup"].inline_keyboard[wrong][0].callback_data
            retry = await practice_screen(store, 1, wrong_click)
            self.assertIn(second["options"][wrong], retry["text"])
            self.assertIn(second["why"], retry["text"])
            self.assertEqual(client.post(API, json=start).json()["errors"], 1)
            other = await store.call(2, "grammar", "start", key)
            self.assertEqual(other["prompt"], first["prompt"])
            self.assertIsNone(other["picked"])
            self.assertFalse(any(t["solved"] for t in (await store.call(2, "grammar"))["lessons"]))
            self.assertEqual(client.get("/api/vocabulary").json(), vocab)

    async def test_telegram_keyboards_for_all_lessons(self):
        store = Profiles(self.cfg)
        self.addAsyncCleanup(store.close)

        async def screen(data):
            page = await practice_screen(store, 1, data)
            self.assertLessEqual(len(page["text"]), 4096)
            buttons = [btn for row in page["reply_markup"].inline_keyboard for btn in row]
            for btn in buttons:
                self.assertTrue(btn.callback_data.startswith("g:"))
                self.assertLessEqual(len(btn.callback_data.encode()), 64)
            return page["text"], {btn.text: btn.callback_data for btn in buttons}

        for level in LEVELS:
            _, menu = await screen("g:level:" + level)
            for lesson in (item for item in LESSONS if item["level"] == level):
                key = lesson["key"]
                with self.subTest(key=key):
                    self.assertIn("g:info:" + key, menu.values())
                    text, info = await screen("g:info:" + key)
                    for field in LESSON_FIELDS:
                        self.assertIn(lesson[field], text)
                    text, buttons = await screen(info["К практике"])
                    for task in lesson["tasks"]:
                        self.assertIn(task["prompt"], text)
                        self.assertNotIn(task["why"], text)
                        correct = task["options"][task["correct"]]
                        result, actions = await screen(buttons[correct])
                        self.assertIn(task["prompt"].replace("___", correct), result)
                        self.assertIn(task["why"], result)
                        text, buttons = await screen(actions["Дальше"])
                    self.assertIn("g:start:" + key, buttons.values())
