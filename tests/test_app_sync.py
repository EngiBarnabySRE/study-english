"""The phone and the server exchange what has changed. Nothing is lost and nothing counts twice."""
from contextlib import closing
import json
from pathlib import Path
import tempfile
import time
import unittest

from service import activity
from service.app_sync import CARD, TABLES, Outdated, SyncError
from service.cards import Vocabulary


def now():
    return int(time.time() * 1000)


class Phone:
    """Keeps the rows as the app does and sends changes."""

    def __init__(self, server, name):
        self.server, self.name, self.rows, self.cursor, self.batches = server, name, {}, {}, 0

    def sync(self, *changes, batch=None, late=0):
        self.batches += 1
        body = {"cursor": self.cursor, "now": now() + late}
        if changes:
            body |= {"changes": [{"at": now() + late, **change} for change in changes],
                     "batch": batch or f"{self.name}{self.batches:07x}"}
        # The answer goes through JSON, as on the real way to the phone.
        answer = json.loads(json.dumps(self.server.app_sync(json.loads(json.dumps(body)), self.name)))
        if answer["full"]:
            self.rows = {}
        for table, key, value in answer["rows"]:
            rows = self.rows.setdefault(table, {})
            if value is None:
                rows.pop(tuple(key), None)
            else:
                rows[tuple(key)] = value
        self.cursor = {"epoch": answer["epoch"], "seq": answer["seq"]}
        self.last = answer
        return answer

    def __getitem__(self, table):
        return self.rows.get(table, {})

    def answered(self, cid, **changes):
        """A card after an answer on the phone, together with its line in the log."""
        base = self["cards"][cid,]
        value = dict(zip(CARD, base)) | {"type": 2, "queue": 2, "due": self.last["today"] + 3, "ivl": 3, "reps": base[5] + 1,
                                         "data": json.dumps({"s": 3.1, "d": 5.2, "dr": .9, "lrt": now() // 1000})} | changes
        return [{"t": "cards", "k": [cid], "v": list(value.values()), "b": base},
                {"t": "reviews", "k": [now() + cid % 1000], "v": [cid, 3, 3, 0, 0, 4000, 0]}]


class ExchangeTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.path = Path(tmp.name).resolve() / "profile"
        self.server = self.enterContext(closing(Vocabulary(self.path)))
        self.server.edit_set(self.server.view()["version"], "study", "all")
        self.a, self.b = Phone(self.server, "aaaaaaaa"), Phone(self.server, "bbbbbbbb")
        self.a.sync()
        self.b.sync()

    def same(self):
        """Everything that a phone holds is what a new phone would get."""
        fresh = Phone(self.server, "cccccccc")
        fresh.sync()
        for phone in (self.a, self.b):
            phone.sync()
            for table in fresh.rows.keys() | phone.rows.keys():
                self.assertEqual(phone[table], fresh[table], table)

    def test_first_and_quiet_exchange(self):
        cards = self.server.library.entries
        self.assertEqual({cid for cid, in self.a["cards"]}, set(cards))
        self.assertEqual({cid for cid, in self.a["texts"]}, set(cards))
        cid = next(iter(cards))
        text = self.a["texts"][cid,]
        self.assertEqual(text[:3], [cards[cid].word, cards[cid].front, cards[cid].short])
        self.assertEqual(self.a.sync()["rows"], [])

    def test_answers_from_the_phone_telegram_and_again(self):
        cid = self.server.view()["card"]["id"]
        change = self.a.answered(cid)
        self.a.sync(*change, batch="0123456789ab")
        card = self.server.col.get_card(cid)
        self.assertEqual((card.type, card.queue, card.ivl, card.reps), (2, 2, 3, 1))
        self.assertAlmostEqual(card.memory_state.stability, 3.1, 3)
        self.assertEqual(self.server.col.db.scalar("select count(*) from revlog"), 1)
        # The answer got lost, and the phone sends the same thing once more.
        self.a.sync(*change, batch="0123456789ab")
        self.assertEqual(self.server.col.db.scalar("select count(*) from revlog"), 1)
        state = self.server.view()
        self.assertNotEqual(state["card"]["id"], cid)
        other = state["card"]["id"]
        self.server.grade(state["version"], 4)
        self.a.sync()
        self.assertEqual(self.a["cards"][other,][5], 1)
        self.assertEqual(len(self.a["reviews"]), 2)
        self.server.undo(self.server.view()["version"])
        self.a.sync()
        self.assertEqual(self.a["cards"][other,][5], 0)
        self.assertEqual(len(self.a["reviews"]), 1)
        self.same()

    def test_two_phones_answer_one_card(self):
        cid = self.server.view()["card"]["id"]
        early, late = self.a.answered(cid, ivl=3), self.b.answered(cid, ivl=9)
        early[1]["k"][0] -= 60_000
        self.b.sync(*late)
        # The first phone was without a network and answered an hour ago.
        self.a.sync(*[{**change, "at": now() - 3_600_000} for change in early])
        self.assertEqual(self.server.col.get_card(cid).ivl, 9)
        self.assertEqual(self.server.col.db.scalar("select count(*) from revlog"), 2)
        self.assertEqual(self.a["cards"][cid,][3], 9)
        self.same()

    def test_a_wrong_clock_does_not_win(self):
        self.a.sync({"t": "reader_position", "k": ["b"], "v": [3]})
        self.b.sync()
        self.a.sync({"t": "reader_position", "k": ["b"], "v": [5]})
        # The clock of the second phone is a day ahead, but its change is older.
        day = 86_400_000
        self.b.sync({"t": "reader_position", "k": ["b"], "v": [4], "at": now() + day - 60_000}, late=day)
        self.assertEqual(self.b["reader_position"]["b",], [5])
        self.same()

    def test_counters_add_up(self):
        day = activity.today()
        key = [day, "drills", "x"]
        activity.record(self.server.library.db, "drills", "x", True)
        for phone in (self.a, self.b):
            phone.sync({"t": "activity", "k": key, "v": [2, 1], "b": [0, 0]})
        self.assertEqual(self.b["activity"][tuple(key)], [5, 3])
        self.same()

    def test_own_cards_and_sets(self):
        answer = self.a.sync({"t": "added", "k": [-1], "v": ["A part of art.", "art", "искусство"]})
        cid = answer["ids"]["-1"]
        self.assertEqual(self.server.library.entries[cid].word, "art")
        self.assertIn("part of <b>art</b>", self.server.col.get_card(cid).note()["Front"])
        self.a.sync({"t": "sets", "k": [555], "v": ["Mine"]}, {"t": "items", "k": [555, cid], "v": []})
        self.b.sync({"t": "sets", "k": [556], "v": ["mine"]})
        self.assertEqual(self.server.library.groups["p555"][2], {cid})
        self.assertEqual(self.server.library.groups["p556"][0], "mine (2)")
        self.a.sync({"t": "selection", "k": [], "v": ["p555"]})
        self.assertEqual(self.server.library.active, "p555")
        self.same()
        self.b.sync({"t": "items", "k": [555, cid], "v": None}, {"t": "sets", "k": [555], "v": None})
        self.assertNotIn("p555", self.server.library.groups)
        self.assertEqual(self.server.library.active, "all")
        self.same()

    def test_a_known_word_keeps_its_place(self):
        cid = self.server.view()["card"]["id"]
        base = self.a["cards"][cid,]
        value = dict(zip(CARD, base)) | {"queue": -1, "data": json.dumps({"cd": json.dumps({"et_known": 1_800_000_000_000})})}
        self.a.sync({"t": "cards", "k": [cid], "v": list(value.values()), "b": base})
        view = self.server.view()
        self.assertNotEqual(view["card"]["id"], cid)
        self.assertEqual(view["known_count"], 1)
        self.same()

    def test_old_and_new_apps(self):
        with self.assertRaises(Outdated):
            self.a.sync({"t": "holograms", "k": [1], "v": [1]})
        for wrong in ({"t": "sets", "k": "p1", "v": ["x"]}, {"t": "sets", "k": ["p1", 2], "v": ["x"]}, {"t": "sets", "k": [[1]], "v": ["x"]},
                      {"t": "sets", "k": ["p1"], "v": ["x"]}, {"t": "sets", "k": [2**70], "v": ["x"]}, {"t": "sets", "k": [1], "v": [["x"]]}, {"t": "reviews", "k": ["x"], "v": None}):
            with self.assertRaises(SyncError):
                self.a.sync(wrong)
        self.same()

    def test_server_comes_back_from_a_backup(self):
        cursor = self.a.cursor
        self.a.cursor = {"epoch": cursor["epoch"], "seq": cursor["seq"] + 1000}
        self.assertTrue(self.a.sync()["full"])
        self.a.cursor = {"epoch": "other", "seq": 1}
        self.assertTrue(self.a.sync()["full"])
        self.same()

    def test_every_table_has_its_columns_and_triggers(self):
        db = self.server.library.db
        triggers = {name for name, in db.execute("select name from sqlite_master where type='trigger'")}
        for table, (keys, columns) in TABLES.items():
            have = {row[1] for row in db.execute(f"pragma table_info({table})")}
            self.assertEqual(have - {"id"}, {*keys, *columns} - {"id"}, table)
            self.assertLessEqual({f"app_{table}_{event}" for event in ("insert", "update", "delete")}, triggers)
