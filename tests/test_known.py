"""Recognising new words must not simulate answers in Anki."""
from contextlib import closing
import json
from pathlib import Path
import tempfile
import unittest

from fastapi.testclient import TestClient

from service.cards import Conflict, Vocabulary
from service.main import Settings, create


def select(v, key="all"):
    return v.edit_set(v.view()["version"], "study", key)["state"]


class KnownWordsTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name).resolve()
        self.path = self.root / "profile"

    def test_skip_replaces_card_without_spending_slot_or_recording_answer(self):
        with closing(Vocabulary(self.path, limit=1)) as v:
            first = select(v)
            cid = first["card"]["id"]
            word = v.library.entries[cid].word
            before = v.col.get_card(cid)
            state = v.mark_known(first["version"])
            self.assertNotEqual(state["card"]["id"], cid)
            self.assertEqual(state["known_undo"], {"id": cid, "word": word})
            self.assertFalse(state["undo"])
            self.assertEqual((state["known_count"], state["seen"]), (1, 0))
            self.assertEqual(state["counts"], [1, 0, 0])
            self.assertEqual(state["week"], first["week"])
            marked = v.col.get_card(cid)
            for field in ("type", "reps", "ivl", "due", "memory_state"):
                self.assertEqual(getattr(marked, field), getattr(before, field))
            self.assertEqual(v.col.db.scalar("select count(*) from revlog"), 0)
            with self.assertRaises(Conflict):
                v.mark_known(first["version"])
            with self.assertRaises(Conflict):
                v.grade(first["version"], 4)
            done = v.grade(state["version"], 4)
            self.assertIsNone(done["card"])
            self.assertIsNone(done["known_undo"])
            self.assertEqual((done["known_count"], done["seen"]), (1, 1))
            self.assertEqual(v.progress()["grades"], [0, 0, 0, 1])
            extra = v.extra(done["version"], 5)
            more = v.mark_known(extra["version"])
            self.assertEqual(more["counts"], [5, 0, 0])
            self.assertTrue(more["extra_today"])
            self.assertFalse(more["undo"])

    def test_last_card_in_set_undo_and_restore_across_sets_and_days(self):
        with closing(Vocabulary(self.path, limit=1)) as v:
            cid = v.library.first["walk"]
            card = v.col.get_card(cid)
            card.custom_data = '{"other":17}'
            v.col.update_card(card)
            key = v.library.edit("create", "", "One", cid, True)
            first = select(v, key)
            empty = v.mark_known(first["version"])
            self.assertIsNone(empty["card"])
            self.assertEqual(empty["extra_options"], [])
            back = v.restore_known(empty["version"], cid)
            self.assertEqual(back["card"]["id"], cid)
            self.assertEqual(back["known_count"], 0)
            self.assertFalse(back["card"]["review"])
            v.mark_known(back["version"])
            page = v.browse("known", "walk")
            self.assertEqual(page["total"], 1)
            self.assertEqual(page["results"][0]["mine"], [key])
            groups = {g["key"]: g for g in page["groups"]}
            for k in (key, "all"):
                self.assertEqual((groups[k]["known"], groups[k]["seen"]), (1, 0))
            v.col.crt -= 86400
        with closing(Vocabulary(self.path)) as v:
            self.assertIsNone(v.view()["card"])
            self.assertEqual(v.view()["known_count"], 1)
            self.assertTrue(v.detail(cid)["known"])
            other = select(v, "agree")
            restored = v.restore_known(other["version"], cid)
            self.assertEqual(restored["active"], "agree")
            self.assertIn(restored["card"]["id"], v.library.groups["agree"][2])
            self.assertFalse(v.detail(cid)["known"])
            self.assertEqual(json.loads(v.col.get_card(cid).custom_data), {"other": 17})
            self.assertEqual(select(v, key)["card"]["id"], cid)

    def test_export_keeps_known_marker_and_queue_without_an_answer(self):
        from anki.collection import Collection, ImportAnkiPackageRequest, ImportAnkiPackageOptions
        from anki.consts import QUEUE_TYPE_SUSPENDED
        from service.library import KNOWN_STAMP
        target = self.root / "known.apkg"
        with closing(Vocabulary(self.path, limit=2)) as v:
            first = select(v)
            v.mark_known(first["version"])
            target.write_bytes(v.export())
        with closing(Collection(str(self.root / "reimport.anki2"))) as check:
            check.import_anki_package(ImportAnkiPackageRequest(
                package_path=str(target), options=ImportAnkiPackageOptions(with_scheduling=True)))
            marked = [check.get_card(cid) for cid in check.db.list("select id from cards where queue=?",
                                                                  QUEUE_TYPE_SUSPENDED)]
            self.assertEqual(len(marked), 1)
            self.assertIn(KNOWN_STAMP, json.loads(marked[0].custom_data))
            self.assertEqual(marked[0].reps, 0)
            self.assertEqual(check.db.scalar("select count(*) from revlog"), 0)

    def test_cannot_skip_reviews_or_restore_unrelated_suspensions(self):
        with closing(Vocabulary(self.path, limit=1)) as v:
            first = select(v)
            cid = first["card"]["id"]
            v.grade(first["version"], 4)
            v.col.sched.set_due_date([cid], "0")
            review = v.view()
            self.assertTrue(review["card"]["review"])
            with self.assertRaises(Conflict):
                v.mark_known(review["version"])
            hidden = v.library.first["get up"]
            v.col.sched.suspend_cards([hidden])
            self.assertEqual(v.browse("known")["total"], 0)
            with self.assertRaises(Conflict):
                v.restore_known(v.view()["version"], hidden)
            self.assertEqual(v.col.get_card(hidden).queue, -1)
            self.assertEqual(v.view()["card"]["id"], cid)

    def test_archived_variants_are_not_known_words(self):
        with closing(Vocabulary(self.path)) as v:
            old = v.library.first["walk"]
            v.add(v.view()["version"], "I walk home.", "walk", "идти")
            keep, = [e.id for e in v.library.entries.values() if e.word == "walk" and e.id != old]
            v.col.sched.suspend_cards([old])
            with v.library.db as db:
                db.execute("insert into archived_variants values(?,?,?,0)", (old, keep, v.library.home))
        with closing(Vocabulary(self.path)) as v:
            self.assertEqual(v.view()["known_count"], 0)
            self.assertEqual(v.browse("known")["total"], 0)
            with self.assertRaises(Conflict):
                v.restore_known(v.view()["version"], old)
            self.assertEqual(v.col.get_card(old).queue, -1)

    def test_http_list_restore_and_stale_requests_are_profile_local(self):
        with TestClient(create(Settings(self.root, "", "", frozenset(), True))) as client:
            path = "/api/vocabulary"
            initial = client.get(path).json()
            first = client.post("/api/library", json={
                "version": initial["version"], "action": "study", "key": "all",
            }).json()["state"]
            cid = first["card"]["id"]
            body = {"version": first["version"]}
            marked = client.post(path + "/known", json=body).json()
            self.assertEqual(client.post(path + "/known", json=body).status_code, 409)
            page = client.get("/api/library", params={"key": "known"}).json()
            self.assertEqual([r["id"] for r in page["results"] if r["known"]], [cid])
            self.assertEqual(client.get("/api/today").json()["state"]["known_count"], 1)
            with closing(Vocabulary(self.path)) as other:
                self.assertEqual(other.view()["known_count"], 0)
            restore = {"version": marked["version"], "cid": cid}
            self.assertEqual(client.post(path + "/restore", json=restore).json()["known_count"], 0)
            self.assertEqual(client.post(path + "/restore", json=restore).status_code, 409)
            self.assertEqual(client.get("/api/library", params={"key": "known"}).json()["total"], 0)
