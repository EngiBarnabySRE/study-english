"""Exercise the real Anki scheduler with disposable, isolated collections."""
import tempfile
import time
import unittest
from contextlib import closing
from pathlib import Path

from anki.consts import CARD_TYPE_LRN, CARD_TYPE_REV, QUEUE_TYPE_LRN

from service.cards import Vocabulary
from service.library import PHRASES


class StudyScopeTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.path = Path(tmp.name) / "profile"

    def study(self, deck, key):
        result = deck.edit_set(deck.view()["version"], "study", key)
        state = result["state"]
        self.assertEqual(state["active"], key)
        self.assertFalse(state["needs_choice"])
        return state

    def ids(self, deck, key):
        return {item["id"] for item in deck.browse(key)["results"]}

    def test_only_selected_new_cards_but_learning_and_due_reviews_from_any_set(self):
        with closing(Vocabulary(self.path, limit=4)) as deck:
            first = self.study(deck, "all")
            due = first["card"]["id"]
            deck.grade(first["version"], 4)

            other = self.study(deck, "agree")
            future = other["card"]["id"]
            another = deck.grade(other["version"], 4)
            learning = another["card"]["id"]
            deck.grade(another["version"], 1)

            # Make two real answers due without sleeping or changing the system clock.
            col = deck.col
            self.assertEqual(col.get_card(due).type, CARD_TYPE_REV)
            col.sched.set_due_date([due], "0")
            self.assertGreater(col.get_card(future).due, col.sched.today)
            step = col.get_card(learning)
            self.assertEqual(step.type, CARD_TYPE_LRN)
            step.due = int(time.time()) - 10 if step.queue == QUEUE_TYPE_LRN else col.sched.today
            col.update_card(step)

            selected = self.ids(deck, "opinion")
            self.assertTrue(selected.isdisjoint({due, future, learning}))
            state = self.study(deck, "opinion")
            self.assertEqual(state["counts"], [1, 1, 1])
            queue = col.sched.get_queued_cards(fetch_limit=50)
            waiting = {entry.card.id for entry in queue.cards}
            self.assertEqual(waiting - selected, {learning, due})
            self.assertEqual(len(waiting & selected), 1)
            self.assertNotIn(future, waiting)

        with closing(Vocabulary(self.path)) as deck:
            state = deck.view()
            self.assertEqual(state["active"], "opinion")
            self.assertFalse(state["needs_choice"])
            self.assertEqual(state["seen"], 3)
            self.assertEqual(state["counts"], [1, 1, 1])
            self.assertEqual({row.card.id for row in deck.col.sched.get_queued_cards(fetch_limit=50).cards},
                             waiting)

    def test_limit_shared_by_all_and_sets_and_restored_by_undo(self):
        with closing(Vocabulary(self.path, limit=3)) as deck:
            first = self.study(deck, "all")
            deck.grade(first["version"], 4)
            for remaining, key in [(2, "agree"), (1, "decline")]:
                state = self.study(deck, key)
                self.assertEqual(state["counts"], [remaining, 0, 0])
                self.assertFalse(state["card"]["review"])
                cid = state["card"]["id"]
                self.assertIn(cid, self.ids(deck, key))
                after = deck.grade(state["version"], 4)
                self.assertEqual(after["counts"][0], remaining - 1)
                restored = deck.undo(after["version"])
                self.assertEqual(restored["counts"], state["counts"])
                self.assertEqual(restored["card"]["id"], cid)
                self.assertEqual(restored["seen"], state["seen"])
                deck.grade(restored["version"], 4)

            for key in ["all", "clarify"]:
                state = self.study(deck, key)
                self.assertIsNone(state["card"])
                self.assertEqual(state["seen"], 3)
                self.assertEqual(state["week"][-1]["reviews"], 3)

        with closing(Vocabulary(self.path)) as deck:
            state = deck.view()
            self.assertEqual(state["active"], "clarify")
            self.assertEqual(state["daily"], 3)
            self.assertIsNone(state["card"])
            self.assertIsNone(self.study(deck, "all")["card"])

    def test_due_review_and_undo_with_no_new_budget(self):
        with closing(Vocabulary(self.path, limit=1)) as deck:
            first = self.study(deck, "clarify")
            cid = first["card"]["id"]
            deck.grade(first["version"], 4)
            deck.col.sched.set_due_date([cid], "0")
            state = self.study(deck, "decline")
            self.assertNotIn(cid, self.ids(deck, "decline"))
            self.assertEqual(state["counts"], [0, 0, 1])
            self.assertTrue(state["card"]["review"])
            self.assertEqual(state["card"]["id"], cid)
            after = deck.grade(state["version"], 4)
            self.assertIsNone(after["card"])
            restored = deck.undo(after["version"])
            self.assertEqual(restored["counts"], [0, 0, 1])
            self.assertEqual(restored["card"]["id"], cid)
            self.assertEqual(restored["active"], "decline")
            self.assertEqual(restored["week"][-1]["reviews"], 1)

    def test_dialogs_installed_once_and_keep_history(self):
        with closing(Vocabulary(self.path)) as deck:
            groups = {g["key"]: g["count"] for g in deck.browse()["groups"] if g["section"] == "phrases"}
            self.assertEqual(groups, {"agree": 20, "decline": 20, "clarify": 20, "opinion": 20})
            ids = {}
            for group in PHRASES:
                results = deck.browse(group["key"])["results"]
                by_phrase = {entry["word"]: entry["id"] for entry in results}
                for item in group["items"]:
                    cid = by_phrase[item["phrase"]]
                    ids[item["id"]] = cid
                    detail = deck.detail(cid)
                    self.assertEqual(detail["front"], item["front"])
                    self.assertIn(f'/{item["ipa"]}/', detail["back"])
                    self.assertIn(item["translation"], detail["back"])
                    self.assertIn(item["note"], detail["back"])
            self.assertEqual(len(ids), 80)
            self.assertEqual(len(set(ids.values())), 80)
            state = self.study(deck, "opinion")
            total = state["total"]
            cid = state["card"]["id"]
            deck.grade(state["version"], 4)

        with closing(Vocabulary(self.path)) as deck:
            self.assertEqual(deck.view()["total"], total)
            self.assertEqual(deck.library.dialogs, ids)
            self.assertEqual(deck.col.get_card(cid).reps, 1)
            self.assertEqual(deck.browse("opinion")["total"], 20)
            self.assertEqual(deck.view()["seen"], 1)
