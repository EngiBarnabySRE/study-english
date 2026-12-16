"""The catalog may grow without changing existing Anki answers."""
from contextlib import closing
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from service.cards import Vocabulary
from service.drills import TRANSLATIONS
from service.library import ALL, PHRASAL, VERBS, VERB_GROUPS, VERB_TERMS, plain


def study(profile, key):
    return profile.edit_set(profile.view()["version"], "study", key)["state"]


class PhrasalTest(unittest.TestCase):
    def test_material(self):
        names = [t for g in VERB_GROUPS for t in g["words"]]
        self.assertEqual(len(names), len(VERB_TERMS))
        self.assertGreaterEqual(len(VERB_TERMS), 168)
        self.assertEqual(len({item["id"] for item in VERBS}), len(VERBS))
        self.assertEqual(len({item["phrase"] for item in VERBS}), len(VERBS))
        for item in VERBS:
            with self.subTest(word=item["phrase"]):
                self.assertIn(item["phrase"], VERB_TERMS)
                self.assertIn("<b>"+item["phrase"]+"</b>", item["front"].lower())
                self.assertEqual(TRANSLATIONS[plain(item["front"])], item["example_ru"])
                for key in ("ipa","translation","example_ru","note"):
                    self.assertTrue(item[key].strip())

    def test_upgrade_and_shared_review(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "profile"
            # Two pre-existing copies, including a personal card and its custom translation.
            with patch("service.library.VERBS", []), closing(Vocabulary(path)) as v:
                for front in ("I get up early.", "They get up late."):
                    v.add(v.view()["version"], front, "get up", "мой перевод")
                cid = v.library.first["get up"]
                original = v.detail(cid)
                mine = v.edit_set(v.view()["version"], "create", name="Утро", cid=cid)["key"]
                # Older clients selected the parent deck when studying all words.
                main = study(v, ALL)
                v.col.set_deck(list(v.library.entries), v.library.home)
                v.col.decks.select(v.library.home)
                self.assertEqual(main["seen"], 0)

            with closing(Vocabulary(path)) as v:
                lib = v.library
                self.assertEqual(v.detail(cid), original)
                self.assertEqual(v.browse(mine)["results"][0]["id"], cid)
                copies = {e.id for e in lib.entries.values() if e.word == "get up"}
                self.assertEqual(len(copies), 2)
                self.assertTrue(copies.isdisjoint(lib.groups[ALL][2]))
                self.assertTrue(copies.isdisjoint(v.col.db.list(
                    "select id from cards where did=?", v.col.decks.selected())))
                self.assertEqual(v.browse("catalog", "get up")["results"][0]["word"], "get up")
                self.assertIn(cid, lib.groups[PHRASAL][2])
                self.assertIn(cid, lib.groups["phrasal_home"][2])
                self.assertFalse(lib.groups[PHRASAL][2] & lib.groups[ALL][2])
                state = study(v, mine)
                v.grade(state["version"], 4)
                v.col.sched.set_due_date([cid], "0")
                count = v.col.card_count()
                history = v.col.db.all("select * from revlog order by id")
                memory = v.col.db.first("select due,ivl,reps,data from cards where id=?", cid)
                for key in (PHRASAL, "agree", ALL):
                    current = study(v, key)
                    self.assertEqual(current["counts"], [4, 0, 1])
                    self.assertEqual(v.col.db.first("select due,ivl,reps,data from cards where id=?", cid), memory)
                    queued = v.col.sched.get_queued_cards(fetch_limit=20).cards
                    self.assertIn(cid, [q.card.id for q in queued if q.card.reps])
                    self.assertTrue(all(q.card.id in lib.groups[key][2] for q in queued if not q.card.reps))
            with closing(Vocabulary(path)) as v:
                self.assertEqual(v.col.card_count(), count)
                self.assertEqual(v.col.db.all("select * from revlog order by id"), history)
                self.assertEqual(v.view()["counts"], [4, 0, 1])
                self.assertEqual(v.view()["active"], ALL)
                self.assertEqual(v.detail(cid), original)
                v.add(v.view()["version"], "A new example.", "example", "пример")
                self.assertEqual(v.col.get_card(v.library.first["example"]).did, v.col.decks.selected())
