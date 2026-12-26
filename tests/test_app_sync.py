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
            body |= {"changes": [{"at": now() + late, "s": self.cursor.get("seq", 0), **change} for change in changes],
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
        self.cursor = {key: answer[key] for key in ("epoch", "seq", "mark")}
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
        # A phone that missed the undo sends the answer again.
        undone = self.server.library.db.execute("select id from app_reviews where gone=1").fetchone()
        self.b.sync({"t": "reviews", "k": list(undone), "v": [other, 3, 3, 0, 0, 4000, 0]})
        self.assertNotIn(undone, self.b["reviews"])
        self.assertEqual(self.server.col.db.scalar("select count(*) from revlog"), 1)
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

    def lesson(self, *actions, key="A101"):
        """Work on a lesson in Telegram."""
        state = self.server.grammar("lesson", key)
        for action in actions:
            state = self.server.grammar(action, key, state["token"], text=(state["task"].get("options") or ["x"])[0])
        return state

    def stored(self, key="A101"):
        row = self.server.library.db.execute("select state from grammar_lesson_session where lesson=?", (key,)).fetchone()
        return json.loads(row[0])

    def test_a_finished_lesson_stays_finished(self):
        self.lesson()
        self.a.sync()
        token, state = self.a["grammar_lesson_session"]["A101",]
        done = json.loads(state) | {"passed": True, "index": 16, "due": "2027-01-01", "last": "2026-12-26"}
        opened = {"t": "grammar_lesson_session", "k": ["A101"], "v": [token, state]}
        # Finished on one phone, then only opened on the other one, which didn't know about it.
        self.a.sync(opened | {"v": [token, json.dumps(done)], "at": now() - 5000})
        self.b.sync(opened)
        self.assertTrue(self.stored()["passed"])
        self.assertTrue(json.loads(self.b["grammar_lesson_session"]["A101",][1])["passed"])
        # The other way round: the finished lesson arrives later, although it was done earlier.
        self.b.sync(opened | {"k": ["A102"]})
        self.a.sync(opened | {"k": ["A102"], "v": [token, json.dumps(done)], "at": now() - 5000, "s": 1})
        self.assertTrue(self.stored("A102")["passed"])
        self.same()

    def test_a_test_keeps_its_best_result(self):
        row = {"t": "grammar_lesson_session", "k": ["quiz:x"]}
        state = {"queue": [], "answers": [], "result": None, "due": None}
        self.a.sync(row | {"v": ["t1", json.dumps(state | {"rounds": 3, "best": 9})], "at": now() - 5000})
        self.b.sync(row | {"v": ["t2", json.dumps(state | {"rounds": 1, "best": 4})]})
        kept = self.stored("quiz:x")
        self.assertEqual((kept["rounds"], kept["best"]), (3, 9))
        self.assertEqual(self.b["grammar_lesson_session"]["quiz:x",][0], "t2")
        self.same()

    def test_answers_to_tests_do_not_replace_each_other(self):
        def answers(text):
            return [{"t": "grammar_lesson_attempts", "k": ["A101", 0, n], "v": [text + str(n), "s", "write", 0, 0, "2026-12-26", None, text + str(n), 0]}
                    for n in range(3)]
        self.a.sync(*answers("a"))
        self.b.sync(*answers("b"))
        stored = [row for row, in self.server.library.db.execute("select answer from grammar_lesson_attempts order by position")]
        self.assertEqual(sorted(stored), ["a0", "a1", "a2", "b0", "b1", "b2"])
        # Both took the same test. The later answer to a task stays, so a corrected mistake doesn't come back.
        self.a.sync()
        place = {"t": "grammar_lesson_attempts", "k": ["A102", 0, 0]}
        self.a.sync(place | {"v": ["t", "s", "write", 0, 0, "2026-12-26", None, "right", 1]})
        self.b.sync(place | {"v": ["t", "s", "write", 0, 0, "2026-12-26", None, "wrong", 0], "at": now() - 60_000})
        self.assertEqual([row[7] for key, row in self.b["grammar_lesson_attempts"].items() if key[0] == "A102"], ["right"])
        self.same()

    def test_telegram_goes_on_after_the_phone_answered_the_same_task(self):
        self.lesson("lesson_answer")
        self.a.sync()
        value = next(iter(self.a["grammar_lesson_attempts"].values()))
        self.a.sync({"t": "grammar_lesson_attempts", "k": ["A101", 1, 1], "v": value, "b": None})
        self.assertEqual(self.lesson("lesson_next", "lesson_answer")["index"], 1)
        self.same()

    def test_new_words_of_the_phone_survive_a_new_card_in_telegram(self):
        cards = [cid for cid, row in sorted(self.a["cards"].items(), key=lambda item: item[1][2])][:3]
        changes = [change for cid, in cards for change in self.a.answered(cid)]
        time.sleep(1.1)
        # A new card gives new places to all new words, but nobody has answered them.
        self.server.add(self.server.view()["version"], "A part of art.", "art", "искусство")
        self.a.sync(*[{**change, "at": now() - 900} for change in changes])
        self.assertEqual([self.a["cards"][cid][5] for cid in cards], [1, 1, 1])
        self.same()

    def test_the_backlog_of_the_phone_does_not_hide_a_later_answer(self):
        cid = self.server.view()["card"]["id"]
        old = [{**change, "at": now() - 3_600_000} for change in self.a.answered(cid)]
        old[0]["v"][-1] = json.dumps({"s": 1.0, "d": 5.2, "lrt": now() // 1000 - 3600})
        note = {"t": "reading_notes", "k": ["x"], "v": ["old"], "s": self.a.cursor["seq"], "at": now() - 3_600_000}
        state = self.server.view()
        self.server.grade(state["version"], 4)
        self.b.sync({"t": "reading_notes", "k": ["x"], "v": ["new"]})
        ivl = self.server.col.get_card(cid).ivl
        # The phone sends its backlog in several requests, and the first answer moves its cursor.
        self.a.sync({"t": "added", "k": [-1], "v": ["A part of art.", "art", "искусство"]})
        self.a.sync(*old, note)
        self.assertEqual(self.server.col.get_card(cid).ivl, ivl)
        self.assertEqual(self.a["cards"][cid,][3], ivl)
        self.assertEqual(self.a["reading_notes"]["x",], ["new"])
        self.assertEqual(self.server.col.db.scalar("select count(*) from revlog"), 2)
        self.same()

    def test_the_time_of_the_change_counts_not_the_time_of_the_exchange(self):
        late, early = now() - 60_000, now() - 3_600_000
        self.b.sync({"t": "reader_position", "k": ["b"], "v": [4], "at": early})
        self.a.sync({"t": "reader_position", "k": ["b"], "v": [9], "at": late})
        self.assertEqual(self.a["reader_position"]["b",], [9])
        self.same()

    def test_a_later_choice_in_telegram_stays(self):
        before = now() - 60_000
        self.server.set_pace(self.server.view()["version"], "custom", 0, False)
        topic = next(key for key in self.server.library.groups if key.startswith("topic") or key not in ("all",))
        self.server.edit_set(self.server.view()["version"], "study", topic)
        self.a.sync({"t": "pace", "k": [], "v": ["standard", 5, True], "at": before}, {"t": "selection", "k": [], "v": ["all"], "at": before})
        self.assertEqual((self.server.pace.config()["new"]["perDay"], self.server.library.active), (0, topic))
        self.assertEqual(self.a["pace"][()]["number"], 0)
        self.assertEqual(self.a["selection"][()], [topic])
        self.a.sync({"t": "pace", "k": [], "v": ["standard", 5, True]}, {"t": "selection", "k": [], "v": ["all"]})
        self.assertEqual((self.server.pace.config()["new"]["perDay"], self.server.library.active), (5, "all"))
        self.same()

    def test_the_phone_hears_what_was_not_accepted(self):
        batch = [{"t": "items", "k": [77, 1], "v": []}, {"t": "drill_words", "k": [1], "v": [1, "2026-12-26"]}]
        answer = self.a.sync(*batch, batch="0123456789ab")
        lost = [["items", [77, 1], None], ["drill_words", [1], None]]
        self.assertEqual(sum(row in lost for row in answer["rows"]), 2)
        # Also when the first answer got lost.
        answer = self.a.sync(*batch, batch="0123456789ab")
        self.assertEqual(sum(row in lost for row in answer["rows"]), 2)

    def test_many_own_cards_and_their_limits(self):
        added = [{"t": "added", "k": [-n], "v": [f"The word zq{n}x is new.", f"zq{n}x", "слово"]} for n in range(1, 6)]
        added += [{"t": "added", "k": [-6], "v": ["Again zq1x here.", "zq1x", "слово"]}, {"t": "added", "k": [-7], "v": ["The word zq2x is new.", "word", "слово"]},
                  {"t": "added", "k": [-8], "v": ["A long " + "x" * 300, "long", "слово"]}]
        before = self.server.library.revision
        ids = self.a.sync(*added)["ids"]
        self.assertEqual(self.server.library.revision, before + 1)
        self.assertEqual(ids["-7"], ids["-2"])
        self.assertEqual(ids["-8"], 0)
        self.assertEqual(len({ids[str(-n)] for n in range(1, 6)} & self.server.library.entries.keys()), 5)
        for wrong in ({"t": "reading_notes", "k": ["x"], "v": ["x" * 1501]}, {"t": "sets", "k": [1], "v": ["x" * 49]},
                      {"t": "grammar_lesson_session", "k": ["x"], "v": ["t", "x" * 60_001]}, {"t": "reader_position", "k": ["x" * 81], "v": [1]}):
            with self.assertRaises(SyncError):
                self.a.sync(wrong)
        self.a.sync(*[{"t": "sets", "k": [n], "v": [f"Set {n}"]} for n in range(1, 220)])
        self.assertEqual(len(self.a["sets"]), 200)
        self.same()

    def test_server_comes_back_from_a_backup(self):
        cursor = self.a.cursor
        self.a.cursor = cursor | {"seq": cursor["seq"] + 1000}
        self.assertTrue(self.a.sync()["full"])
        # The log has already reached the same number again, but the visit isn't the same.
        self.a.cursor = self.a.cursor | {"mark": "0" * 12}
        self.assertTrue(self.a.sync()["full"])
        before = self.a.cursor
        self.a.sync({"t": "reader_position", "k": ["b"], "v": [3]})
        # The answer to the latest visit got lost. The phone knows only the one before it.
        self.a.cursor = before
        self.assertFalse(self.a.sync()["full"])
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
