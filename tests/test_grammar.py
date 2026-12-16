import asyncio
from datetime import date, timedelta
import sqlite3
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from fastapi.testclient import TestClient

from service.grammar import Grammar, LESSONS, REVIEW, StalePractice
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
        self.assertEqual(set(REVIEW), {lesson["key"] for lesson in LESSONS})
        ids = set()
        for lesson in LESSONS:
            with self.subTest(lesson=lesson["key"]):
                examples = REVIEW[lesson["key"]]
                self.assertGreaterEqual(len({ex["context"] for ex in examples}), 6)
                self.assertGreaterEqual(len({ex["example"] for ex in examples}), 6)
                self.assertTrue(all(ex["why"].strip() for ex in examples))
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

    def test_spaced_recall_real_gaps_journal_and_activity(self):
        db = sqlite3.connect(self.cfg.root / "sets.sqlite")
        self.addCleanup(db.close)
        key = LESSONS[0]["key"]
        day = date(2027, 2, 1)
        with patch("service.grammar.today", lambda: day.isoformat()), \
             patch("service.activity.today", lambda: day.isoformat()):
            grammar = Grammar(db)

            def submit(mode, correct, token=""):
                q = grammar(mode, key, token)
                self.assertNotIn("example", q)
                self.assertNotIn("why", q)
                with self.assertRaises(StalePractice):
                    grammar("rate", key, q["token"], correct)
                shown = grammar("reveal", key, q["token"], text="My own answer")
                with self.assertRaises(StalePractice):
                    grammar("reveal", key, q["token"])
                self.assertEqual(Grammar(db)(mode, key, token), shown)
                result = grammar("rate", key, shown["token"], correct)
                with self.assertRaises(StalePractice):
                    grammar("rate", key, shown["token"], correct)
                return q["context"], result

            first, result = submit("write", 1)
            contexts = {first}
            for delay in (1, 3, 7, 14, 30):
                self.assertEqual(grammar.daily(day.isoformat())["due"], 0)
                with self.assertRaises(StalePractice):
                    grammar("review", key)
                day += timedelta(days=delay)
                self.assertEqual(result["due"], day.isoformat())
                self.assertEqual(grammar.daily(day.isoformat())["due"], 1)
                context, result = submit("review", 1)
                if delay == 7:
                    trends = grammar()["trends"]
                    self.assertIn(dict(key=key,mode="review",previous=2,oldOk=2,current=1,nowOk=1),trends)
                    self.assertIn(dict(key=key,mode="write",previous=1,oldOk=1,current=0,nowOk=0),trends)
                self.assertEqual(result["gap"], delay)
                contexts.add(context)
            self.assertEqual(len(contexts), 6)
            self.assertIsNone(result["due"])
            failed, _ = submit("write", 0)
            journal = grammar()["diary"]
            self.assertEqual(journal[0]["answer"], "My own answer")
            self.assertEqual(grammar()["daily"]["errors"], 1)
            self.assertEqual(submit("retry", 1, journal[0]["id"])[0], failed)
            self.assertTrue(grammar()["diary"][0]["fixed"])
            self.assertEqual(grammar()["daily"]["errors"], 0)
            day += timedelta(days=4)
            _, result = submit("review", 0)
            self.assertEqual(result["gap"], 4)
            self.assertEqual(result["due"], (day + timedelta(days=1)).isoformat())
            self.assertEqual(grammar()["stats"]["review"], {"attempts": 6, "correct": 5})
            self.assertEqual(grammar()["stats"]["retry"], {"attempts": 1, "correct": 1})
            self.assertEqual(db.execute("select sum(attempts),sum(correct) from activity where area='grammar'").fetchone(),
                             (9, 7))

    async def test_written_review_resumes_in_chat_and_moves_route(self):
        lesson = LESSONS[0]
        key = lesson["key"]
        with TestClient(create(self.cfg)) as client:
            def post(action, **kwargs):
                response = client.post(API, json=dict(action=action, key=key, **kwargs))
                self.assertEqual(response.status_code, 200, response.text)
                return response.json()
            q = await asyncio.to_thread(post, "start")
            wrong = (lesson["tasks"][0]["correct"] + 1) % 3
            answer = post("answer", picked=wrong, token=q["token"])
            self.assertEqual(client.get(API).json()["diary"][0]["answer"], q["options"][wrong])
            q = post("next", token=answer["token"])
            for task in lesson["tasks"][1:] + lesson["tasks"][:1]:
                answer = post("answer", picked=task["correct"], token=q["token"])
                q = post("next", token=answer["token"])
            self.assertEqual(client.get(API).json()["daily"]["next"], key)
            q = post("write")
            post("reveal", token=q["token"], text="I am in the garden.")
        with TestClient(create(self.cfg)) as client:
            store = client.app.state.profiles
            shown = await practice_screen(store, 1, "g:write:" + key)
            self.assertIn("I am in the garden.", shown["text"])
            click = shown["reply_markup"].inline_keyboard[0][1].callback_data
            self.assertLessEqual(len(click.encode()), 64)
            await practice_screen(store, 1, click)
            with self.assertRaises(StalePractice):
                await practice_screen(store, 1, click)
            summary = client.get(API).json()
            self.assertEqual(summary["daily"]["solved"], 1)
            self.assertEqual(summary["daily"]["next"], LESSONS[1]["key"])
            self.assertEqual(summary["stats"]["choice"], {"attempts": 5, "correct": 4})
            self.assertEqual(summary["stats"]["write"], {"attempts": 1, "correct": 1})
            self.assertEqual((await store.call(2, "grammar"))["daily"]["solved"], 0)
