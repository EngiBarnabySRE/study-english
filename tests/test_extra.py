"""One-day extensions exercise Anki's real scheduler in throwaway profiles."""
from contextlib import closing
from pathlib import Path
import tempfile
import unittest

from fastapi.testclient import TestClient

from service.cards import Conflict, Vocabulary
from service.main import Settings, create


def choose(v, key="all"):
    return v.edit_set(v.view()["version"], "study", key)["state"]


def answer(v, state, count):
    for _ in range(count):
        assert state["card"] is not None
        state = v.grade(state["version"], 4)
    return state


class ExtraCardsTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name).resolve()
        self.path = self.root / "profile"

    def test_extend_twice_resume_undo_and_rollover(self):
        with closing(Vocabulary(self.path, limit=3)) as v:
            first = choose(v)
            self.assertEqual(first["extra_options"], [])
            with self.assertRaises(Conflict):
                v.extra(first["version"], 5)
            done = answer(v, first, 3)
            self.assertEqual(done["extra_options"], [5, 10, 20])
            self.assertTrue(done["undo"])
            undone = v.undo(done["version"])
            self.assertEqual(undone["counts"], [1, 0, 0])
            done = answer(v, undone, 1)
            before = v.col.db.all("select id,ivl,due,data from cards where reps>0 order by id")
            history = v.col.db.all("select * from revlog order by id")
            preset = v.pace.config()
            extra = v.extra(done["version"], 5)
            self.assertEqual(extra["counts"], [5, 0, 0])
            self.assertEqual(extra["daily"],3)
            self.assertEqual(extra["pace"]["mode"],"calm")
            self.assertEqual(v.pace.config(),preset)
            self.assertEqual(v.col.db.all("select id,ivl,due,data from cards where reps>0 order by id"),before)
            self.assertEqual(v.col.db.all("select * from revlog order by id"),history)
            self.assertFalse(extra["undo"])
            self.assertTrue(extra["extra_today"])
            self.assertEqual(extra["extra_options"],[])
            self.assertEqual(extra["seen"],3)
            with self.assertRaises(Conflict):
                v.extra(done["version"], 5)
            with self.assertRaises(Conflict):
                v.extra(extra["version"], 10)
            last = answer(v, extra, 1)
            undo = v.undo(last["version"])
            self.assertEqual(undo["card"]["id"], extra["card"]["id"])
            self.assertEqual(undo["counts"],[5,0,0])
            more = answer(v,undo,5)
            self.assertEqual(more["seen"],8)
            second = v.extra(more["version"], 10)
            self.assertEqual(second["counts"],[10,0,0])
            answer(v,second,2)
        with closing(Vocabulary(self.path)) as v:
            s = v.view()
            self.assertEqual((s["counts"],s["daily"],s["seen"]),([8,0,0],3,10))
            self.assertEqual(v.col.decks.current()["newToday"][1], 10)
            v.col.crt -= 86400  # Advance the scheduler day on this disposable profile.
        with closing(Vocabulary(self.path)) as v:
            s = v.view()
            self.assertEqual(s["counts"][0],3)
            self.assertEqual(s["daily"],3)
            self.assertFalse(s["extra_today"])
            self.assertEqual(s["seen"],10)

    def test_selected_set_only_no_spill_and_no_suspended_or_buried(self):
        with closing(Vocabulary(self.path, limit=1)) as v:
            ids = [v.library.first[w] for w in ("walk","warm","late","close")]
            key = v.library.edit("create","","Four",ids[0],True)
            for cid in ids[1:]:
                v.library.edit("membership",key,"",cid,True)
            v.col.sched.suspend_cards([ids[2]])
            v.col.sched.bury_cards([ids[3]])
            first = choose(v,key)
            self.assertIn(first["card"]["id"],ids[:2])
            done = answer(v,first,1)
            self.assertEqual(done["extra_options"],[1])
            for invalid in (True,0,2,5,20):
                with self.assertRaises(Conflict):
                    v.extra(done["version"],invalid)
            last = v.extra(done["version"],1)
            self.assertEqual(last["active"],key)
            self.assertEqual({first["card"]["id"],last["card"]["id"]},set(ids[:2]))
            empty = answer(v,last,1)
            self.assertIsNone(empty["card"])
            self.assertEqual(empty["extra_options"],[])
            self.assertIsNone(choose(v)["card"])
            self.assertEqual(v.view()["extra_options"],[5,10,20])

    def test_short_batch_and_switching_sets(self):
        with closing(Vocabulary(self.path,limit=12)) as v:
            done = answer(v,choose(v,"agree"),12)
            self.assertEqual(done["extra_options"],[5,8])
            batch = v.extra(done["version"],8)
            self.assertEqual(batch["counts"][0],8)
            again = choose(v,"clarify")
            self.assertEqual(again["counts"][0],8)
            self.assertIn(again["card"]["id"],v.library.groups["clarify"][2])
            self.assertEqual(answer(v,again,8)["extra_options"],[5,10,12])

    def test_changing_the_regular_pace_and_review_cap(self):
        with closing(Vocabulary(self.path,limit=10)) as v:
            done = answer(v,choose(v),10)
            reduced = v.limit(done["version"],3)
            extra = v.extra(reduced["version"],5)
            self.assertEqual(extra["counts"],[5,0,0])
            paused = v.limit(extra["version"],0)
            self.assertEqual(paused["counts"],[0,0,0])
            self.assertFalse(paused["extra_today"])
            self.assertEqual(paused["daily"],0)
            for did in (v.library.home,v.col.decks.selected()):
                deck = v.col.decks.get(did)
                deck["reviewLimit"] = 12
                v.col.decks.update_dict(deck)
            self.assertEqual(v.view()["extra_options"],[2])
            result = answer(v,v.extra(v.view()["version"],2),2)
            self.assertEqual(result["daily"],0)
            self.assertEqual(result["extra_options"],[])
            self.assertEqual(v.col.decks.current()["reviewLimit"],12)

    def test_review_due_between_offer_and_click(self):
        with closing(Vocabulary(self.path,limit=1)) as v:
            first = choose(v)
            done = answer(v,first,1)
            v.col.sched.set_due_date([first["card"]["id"]],"0")
            with self.assertRaises(Conflict):
                v.extra(done["version"],5)
            review = v.view()
            self.assertTrue(review["card"]["review"])
            self.assertEqual(review["extra_options"],[])
            self.assertFalse(review["extra_today"])

    def test_http_stale_controls_and_isolation(self):
        settings = Settings(self.root,"","",frozenset(),True,daily=1)
        with TestClient(create(settings)) as client:
            path = "/api/vocabulary"
            state = client.get(path).json()
            done = client.post(path+"/answer",json={"version":state["version"],"rating":4}).json()
            def send(n):
                return client.post(path+"/extra",json={"version":done["version"],"amount":n})
            for invalid in (-1,0,True,21,5.5,"5"):
                self.assertEqual(send(invalid).status_code,422)
            self.assertEqual(send(2).status_code,409)
            batch = send(20).json()
            self.assertEqual(batch["counts"],[20,0,0])
            self.assertEqual(send(20).status_code,409)
            self.assertEqual(client.get("/api/today").json()["state"]["counts"],[20,0,0])
            with closing(Vocabulary(self.path,limit=1)) as other:
                self.assertEqual(other.view()["counts"],[1,0,0])
