"""Reading library, daily activity and private vocabulary integration."""
import asyncio
import hashlib
import hmac
import json
import re
import tempfile
import time
import unittest
from contextlib import closing
from datetime import date, timedelta
from pathlib import Path
from unittest.mock import patch
from urllib.parse import urlencode

from fastapi.testclient import TestClient

from service.activity import today
from service.cards import Vocabulary
from service.invites import Invitations
from service.main import Settings, create
from service.reading import LEVELS, TOPICS, WORD, scheduled, stories
from service.catalog import get_article, sections


def headers(uid):
    fields = {"auth_date": str(int(time.time())), "query_id": "test",
              "user": json.dumps({"id": uid, "first_name": "Reader"})}
    key = hmac.digest(b"WebAppData", b"1:fake", "sha256")
    data = "\n".join(f"{k}={v}" for k, v in sorted(fields.items()))
    fields["hash"] = hmac.new(key, data.encode(), hashlib.sha256).hexdigest()
    return {"X-Telegram-Init-Data": urlencode(fields)}


async def idle_bot(*args, **kwargs):
    await asyncio.Event().wait()


class ReadingTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.day = date.fromisoformat(today())
        self.enterContext(patch("service.reading.today", return_value=self.day.isoformat()))
        self.enterContext(patch("service.activity.today", return_value=self.day.isoformat()))

    def assert_unanswered(self, result):
        self.assertIsNone(result["score"])
        self.assertIsNone(result["answers"])
        self.assertEqual(len(result["questions"]), 3 if result["key"].startswith("text_") else 2)
        for question in result["questions"]:
            self.assertEqual(set(question), {"q", "options"})
            self.assertEqual(len(set(question["options"])), 3)
        for item in result["library"]:
            self.assertEqual(set(item), {"key", "title", "topic", "read"})
        for part in result["parts"]:
            self.assertEqual(set(part), {"en", "ru", "words"})

    def test_each_story_at_every_level_and_answer_keys(self):
        library = stories()
        self.assertEqual({s["topic"] for s in library.values()}, set(TOPICS) - {"all"})
        self.assertEqual(LEVELS, ("A1", "A2", "B1", "B2"))
        with closing(Vocabulary(self.root / "reader")) as profile:
            read = profile.reading
            for length, level in enumerate(LEVELS, 1):
                read({"action": "settings", "level": level, "topic": "all", "kind": "short"})
                for key, article in library.items():
                    with self.subTest(story=key, level=level):
                        result = read({"action": "open", "key": key})
                        self.assert_unanswered(result)
                        self.assertEqual(result["level"], level)
                        self.assertEqual(result["section"], article["topic"])
                        expected_length = 2 if article.get("mini") else length
                        self.assertEqual(len(result["parts"]), expected_length)
                        self.assertEqual(len(article["parts"]), 2 if article.get("mini") else len(LEVELS))
                        for source, part in zip(article["parts"], result["parts"]):
                            self.assertTrue(source["en"] and source["ru"])
                            self.assertEqual((part["en"], part["ru"]), (source["en"], source["ru"]))
                            tokens = {w.lower().replace("’", "'") for w in WORD.findall(part["en"])}
                            self.assertTrue(set(part["words"]) <= tokens)
                            focus = {w: info["meaning"] for w, info in part["words"].items() if info["focus"]}
                            self.assertEqual(focus, source["words"])
                            self.assertIn(len(focus), (1,) if article.get("mini") else range(3, 6))
                            self.assertTrue(all(focus.values()))
                        questions = [article["bonus"], sections(article,level)[-1]]
                        correct = [q["correct"] for q in questions]
                        for source, displayed in zip(questions, result["questions"]):
                            self.assertEqual(displayed, {k: source[k] for k in ("q", "options")})
                            self.assertIn(source["correct"], range(3))
                            self.assertRegex(source["why"], r"[a-zA-Z]{3,}")
                        graded = read({"action": "answer", "key": key, "level": level, "answers": correct})
                        self.assertEqual(graded["score"], 2)
                        self.assertEqual(graded["answers"], correct)
                        self.assertEqual([q["correct"] for q in graded["questions"]], correct)
                        self.assertEqual([q["why"] for q in graded["questions"]], [q["why"] for q in questions])
                        self.assertTrue(next(s["read"] for s in graded["library"] if s["key"] == key))

    def test_rotation_by_topic_and_manual_library(self):
        start = self.day
        for topic in TOPICS:
            expected = {k for k, s in stories().items() if topic == "all" or s["topic"] == topic}
            size = len(expected)
            self.assertGreater(size, 0)
            first = start - timedelta(days=start.toordinal() % size)
            cycle = [scheduled((first + timedelta(days=i)).isoformat(), topic) for i in range(size + 1)]
            self.assertEqual({s["key"] for s in cycle[:-1]}, expected)
            self.assertEqual(cycle[0], cycle[-1])
            if topic == "all":
                subjects = set(TOPICS) - {"all"}
                self.assertEqual({s["topic"] for s in cycle[:len(subjects)]}, subjects)
        with closing(Vocabulary(self.root / "reader")) as profile:
            read = profile.reading
            selected = read({"action": "settings", "level": "B1", "topic": "travel", "kind":"short"})
            different = next(row for row in selected["library"] if row["topic"] != selected["topic"])
            other = read({"action": "open", "key": different["key"]})
            self.assertEqual(other["section"], different["topic"])
            self.assertEqual(other["today"], selected["key"])
            self.assertEqual(other["topic"], "travel")
            self.assertEqual(read()["key"], selected["key"])
            self.assertEqual(read.daily(start.isoformat())["key"], scheduled(start.isoformat(), "travel")["key"])
        with closing(Vocabulary(self.root / "reader")) as reopened:
            self.assertEqual(reopened.reading.settings()[:2], ("B1", "travel"))

    def test_first_attempt_counts_once_per_day_story_and_level(self):
        with closing(Vocabulary(self.root / "reader")) as profile:
            read = profile.reading
            db = profile.library.db
            key = read({"action": "settings", "level": "A1", "topic": "all", "kind": "short"})["key"]
            good = [stories()[key]["bonus"]["correct"], sections(stories()[key],"A1")[-1]["correct"]]
            bad = [good[0], (good[1] + 1) % 3]
            payload = {"action": "answer", "key": key, "level": "A1"}
            for offset, (picks, expected) in enumerate([(bad, 1), (good, 2)]):
                day = (self.day + timedelta(days=offset)).isoformat()
                with patch("service.reading.today", return_value=day), patch("service.activity.today", return_value=day):
                    self.assert_unanswered(read({"action": "open", "key": key}))
                    result = read({**payload, "answers": picks})
                    self.assertEqual(result["score"], expected)
                    repeat = read({**payload, "answers": good if picks == bad else bad})
                    self.assertEqual(repeat, result)
                    self.assertEqual(read({"action": "open", "key": key}), result)
                    row = db.execute("select attempts,correct from activity where day=? and area='reading' "
                                     "and item=?", (day, key)).fetchone()
                    self.assertEqual(row, (1, int(expected == 2)))
            self.assertEqual(db.execute("select count(*) from reading_log").fetchone()[0], 2)

    def test_api_public_registration_signed_profiles_and_private_bookmarks(self):
        with closing(Vocabulary(self.root / "source")) as donor:
            existing = donor.library.entries[donor.view()["card"]["id"]].word
            key, old_part = next(
                (k, i) for k, story in stories().items() for i, part in enumerate(story["parts"][:2])
                if existing in WORD.findall(part["en"].lower()) and existing not in part["words"]
            )
            new_part, fresh, meaning = next(
                (i, word, value) for i, part in enumerate(stories()[key]["parts"][:2])
                for word, value in part["words"].items() if word not in donor.library.first
            )
            (self.root / "seed.apkg").write_bytes(donor.export())
        cfg = Settings(self.root, "1:fake", "https://example.org/", frozenset(), public=True)
        url = "/api/reading"
        a, b = headers(51), headers(52)
        with patch("service.main.serve_bot", idle_bot), TestClient(create(cfg)) as client:
            for method in ["GET", "POST"]:
                body = {"json": {"action": "open"}} if method == "POST" else {}
                self.assertEqual(client.request(method, url, **body).status_code, 401)
                self.assertEqual(client.request(method, url, headers=a, **body).status_code, 403)
            self.assertFalse((self.root / "profiles").exists())
            with closing(Invitations(self.root)) as members:
                members.register(51)
                members.register(52)

            def post(payload):
                result = client.post(url, headers=a, json=payload)
                self.assertEqual(result.status_code, 200, result.text)
                self.assertEqual(result.headers["Cache-Control"], "no-store")
                return result.json()

            self.assert_unanswered(client.get(url, headers=a).json())
            self.assertEqual(post({"action": "settings", "topic": "travel", "level": "A2"})["level"], "A2")
            current = client.get("/api/vocabulary", headers=a).json()
            cid = current["card"]["id"]
            self.assertIn(f"<b>{existing}</b>", current["card"]["front"].lower())
            graded = client.post("/api/vocabulary/answer", headers=a,
                                 json={"version": current["version"], "rating": 4})
            self.assertEqual(graded.status_code, 200)
            alternate = next(k for k in stories() if k != key)
            recommendation = post({"action": "open", "key": alternate})["recommendation"]
            self.assertIsNotNone(recommendation)
            self.assertNotEqual(recommendation["key"], alternate)
            self.assertEqual(recommendation["count"], 1)
            self.assertIsNone(client.get(url, headers=b).json()["recommendation"])
            info = post({"action": "open", "key": key})
            known = info["parts"][old_part]["words"][existing]
            self.assertTrue(known["seen"] and known["meaning"])
            self.assertFalse(known["saved"] or known["focus"])
            for part, word, added in [(old_part, existing, 0), (new_part, fresh, 1)]:
                save = {"action": "save", "level": "A2", "key": key, "word": word, "part": part}
                saved = post(save)
                self.assertTrue(saved["parts"][part]["words"][word]["saved"])
                self.assertEqual(post(save), saved)
                self.assertEqual(client.get("/api/vocabulary", headers=a).json()["total"], current["total"] + added)
            groups = client.get("/api/library", headers=a).json()["groups"]
            mine, = [g for g in groups if g["mine"]]
            self.assertEqual((mine["name"], mine["count"]), ("Из чтения", 2))
            items = client.get("/api/library", headers=a, params={"key": mine["key"]}).json()["results"]
            by_word = {item["word"]: item["id"] for item in items}
            self.assertEqual(by_word[existing], cid)
            card = client.get(f"/api/library/{by_word[fresh]}", headers=a).json()
            self.assertIn(f"<b>{fresh}</b>", card["front"].lower())
            self.assertIn(re.sub("</?b>", "", card["front"]), info["parts"][new_part]["en"])
            self.assertIn(meaning, card["back"])
            post({"action": "answer", "level": "A2", "key": key, "answers": [0, 0]})

            self.assertEqual(client.get(url, headers=b).json()["level"], "A1")
            client.post(url, headers=b, json={"action": "settings", "level": "A2", "topic": "travel"})
            other = client.post(url, headers=b, json={"action": "open", "key": key}).json()
            self.assert_unanswered(other)
            self.assertFalse(other["parts"][new_part]["words"][fresh]["saved"])
            self.assertFalse(other["parts"][old_part]["words"][existing]["seen"])
            self.assertFalse(any(g["mine"] for g in client.get("/api/library", headers=b).json()["groups"]))
            self.assertEqual(client.get("/api/vocabulary", headers=b).json()["total"], current["total"])
        with closing(Vocabulary(self.root / "profiles" / "51" / "vocabulary")) as reopened:
            self.assertEqual(reopened.reading({"action": "open", "key": key})["answers"], [0, 0])
            self.assertEqual(reopened.browse(mine["key"])["total"], 2)

    def test_bad_inputs_and_stale_level_have_no_side_effects(self):
        with TestClient(create(Settings(self.root, "", "", frozenset(), demo=True))) as client:
            url = "/api/reading"
            article = client.get(url).json()
            key = article["key"]
            before = client.get("/api/vocabulary").json()
            answer = {"action": "answer", "key": key, "level": "A1"}
            word = next(iter(get_article(key)["parts"][0]["words"]))
            later = "nonexistent"
            save = {"action": "save", "key": key, "level": "A1", "word": word, "part": 0}
            for bad in [
                {"action": "other"}, {"action": "open", "key": []},
                {"action": "settings", "level": "C1", "topic": "life"},
                {"action": "settings", "level": "B1", "topic": []},
                {**save, "word": "unlisted"}, {**save, "part": False}, {**save, "part": 1, "word": later},
                {**save, "level": "B2"}, {**answer, "level": "A2", "answers": [0, 0, 0]},
                {"action": "answer", "level": "A1", "answers": [0, 0, 0]},
                *[{**answer, "answers": x} for x in ([], [True, 1, 0], [-1, 0, 0], [0, 0, 3], [1, 2, 1, 0], "120")],
            ]:
                with self.subTest(payload=bad):
                    self.assertEqual(client.post(url, json=bad).status_code, 422)
            self.assertEqual(client.get(url).json(), article)
            self.assertEqual(client.get("/api/vocabulary").json()["total"], before["total"])
            self.assertFalse(any(g["mine"] for g in client.get("/api/library").json()["groups"]))
