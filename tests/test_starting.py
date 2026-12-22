"""Choosing a starting level hides simple words at once and gives exactly them back."""
from contextlib import closing
from pathlib import Path
import tempfile
import unittest

from fastapi.testclient import TestClient

from service import starting
from service.cards import Conflict, Vocabulary
from service.library import WORD_LEVEL, normal
from service.main import Settings, create


class StartingLevelTest(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory())).resolve()

    def profile(self):
        return self.enterContext(closing(Vocabulary(self.root / "profile", limit=5)))

    def level(self, v, cid):
        return WORD_LEVEL.get(normal(v.library.entries[cid].word))

    def fresh_levels(self, v):
        return {self.level(v, cid) for cid in v.library.fresh() if cid in v.library.entries}

    def test_lower_levels_leave_the_queue_and_come_back(self):
        v = self.profile()
        state = v.view()
        self.assertIsNone(state["start"])
        self.assertTrue(state["needs_choice"])
        before = v.library.fresh()
        state = v.set_start(state["version"], "B1")
        self.assertEqual((state["start"], state["needs_choice"], state["active"]), ("B1", False, "all"))
        self.assertFalse(self.fresh_levels(v) & {"A1", "A2"})
        self.assertGreater(state["known_count"], 0)
        self.assertEqual(before - v.library.fresh(), set(v.library.known))
        self.assertEqual({self.level(v, cid) for cid in v.library.known}, {"A1", "A2"})
        self.assertEqual(v.col.db.scalar("select count(*) from revlog"), 0)
        # A smaller step returns one level and keeps the other.
        state = v.set_start(state["version"], "A2")
        self.assertEqual({self.level(v, cid) for cid in v.library.known}, {"A1"})
        state = v.set_start(state["version"], "A1")
        self.assertEqual((state["start"], state["known_count"]), ("A1", 0))
        self.assertEqual(v.library.fresh(), before)

    def test_own_choices_and_started_words_stay(self):
        v = self.profile()
        words = v.library.by_level()
        started, single, saved, *_ = [cid for cid in words["A1"]]
        v.library.edit("create", "", "Мои слова", saved, True)
        v.library.set_known(v.col.get_card(single), True)
        card = v.col.get_card(started)
        card.type, card.queue, card.reps, card.ivl = 2, 2, 1, 10
        v.col.update_card(card)
        state = v.set_start(v.view()["version"], "A2")
        self.assertNotIn(started, v.library.known)
        self.assertNotIn(saved, v.library.known)
        self.assertEqual(state["known_count"], len(words["A1"]) - 2)
        v.set_start(state["version"], "A1")
        self.assertEqual(set(v.library.known), {single})
        self.assertEqual(v.col.get_card(started).queue, 2)

    def test_choice_survives_reopening_and_an_interruption(self):
        with closing(Vocabulary(self.root / "profile", limit=5)) as v:
            count = v.set_start(v.view()["version"], "A2")["known_count"]
        with closing(Vocabulary(self.root / "profile", limit=5)) as v:
            state = v.view()
            self.assertEqual((state["start"], state["known_count"]), ("A2", count))
            self.assertEqual(v.set_start(state["version"], "A2")["known_count"], count)
            # The stamp was written, but the cards were not.
            v.library.mark(list(v.library.known), None)
            self.assertEqual(v.set_start(v.view()["version"], "A2")["known_count"], count)

    def test_a_skipped_level_is_no_longer_studied_as_a_set(self):
        v = self.profile()
        key = next(k for k in ("level_a1", "mix_a1") if k in v.library.groups)
        state = v.edit_set(v.view()["version"], "study", key)["state"]
        self.assertEqual(state["active"], key)
        self.assertEqual(v.set_start(state["version"], "A2")["active"], "all")

    def test_examples_belong_to_their_levels(self):
        for level, words in starting.EXAMPLES.items():
            for word in words:
                self.assertEqual(WORD_LEVEL[word], level, word)

    def test_chat_points_to_the_level_after_a_few_known_words(self):
        from service.chat import render
        v = self.profile()
        state = v.edit_set(v.view()["version"], "study", "all")["state"]
        for _ in range(2):
            state = v.mark_known(state["version"])
        self.assertNotIn("Начальный уровень", render(state)["text"])
        state = v.mark_known(state["version"])
        self.assertIn("Начальный уровень", render(state)["text"])
        state = v.set_start(state["version"], "A1")
        self.assertNotIn("Начальный уровень", render(state)["text"])

    def test_api(self):
        client = self.enterContext(TestClient(create(Settings(self.root, "", "", frozenset(), demo=True))))
        page = client.get("/api/vocabulary/start").json()
        self.assertIsNone(page["start"])
        self.assertEqual([p["level"] for p in page["levels"]], [
            level for level in starting.LEVELS if level in {p["level"] for p in page["levels"]}])
        version = client.get("/api/vocabulary").json()["version"]
        state = client.post("/api/vocabulary/start", json={"version": version, "level": "A2"}).json()
        self.assertEqual(state["start"], "A2")
        again = client.post("/api/vocabulary/start", json={"version": version, "level": "A1"})
        self.assertEqual(again.status_code, 409)
        for level in ("A0", "", 3):
            res = client.post("/api/vocabulary/start", json={"version": state["version"], "level": level})
            self.assertEqual(res.status_code, 422)
        with self.assertRaises(Conflict):
            self.profile().set_start("x", "A2")


if __name__ == "__main__":
    unittest.main()
