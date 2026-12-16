"""Ranking examples, isolated Anki histories, and a 2k-item query budget."""
from contextlib import closing
from datetime import datetime
from pathlib import Path
import sqlite3
import tempfile
from types import SimpleNamespace
import unittest

from service.cards import Vocabulary
from service.personal import length_bounds, rank


DAY = "2027-02-14"
CUTOFF = int(datetime(2027, 2, 15, 4).timestamp())
DAY_MS = 86_400_000


def article(key, text="", words=200, level="B1", topic="sea", genre="story", grammar=()):
    return dict(key=key, title=key, level=level, words=words, topic=topic, genre=genre,
                grammar=grammar, tokens=frozenset(text.split()))


class PersonalTest(unittest.TestCase):
    def setUp(self):
        self.db = sqlite3.connect(":memory:")
        self.addCleanup(self.db.close)
        self.db.executescript("""
            create table cards(id integer primary key,reps integer);
            create table revlog(id integer primary key,cid integer,ease integer);
        """)
        self.queries = []

        def all_rows(sql, *args):
            self.queries.append(sql)
            return self.db.execute(sql, args).fetchall()
        col = SimpleNamespace(db=SimpleNamespace(all=all_rows), sched=SimpleNamespace(day_cutoff=CUTOFF))
        self.lib = SimpleNamespace(col=col, entries={})

    def card(self, word, days=None, grade=3, reps=1):
        cid = len(self.lib.entries) + 1
        self.lib.entries[cid] = SimpleNamespace(word=word)
        self.db.execute("insert into cards values(?,?)", (cid, reps))
        if days is not None:
            self.db.execute("insert into revlog values(?,?,?)", (CUTOFF*1000-days*DAY_MS+cid, cid, grade))
        return cid

    def suggest(self, items, read=(), ratings=None, grammar=None, day=DAY, **prefs):
        return rank(self.lib, items, prefs, day, set(read), ratings or {}, grammar)

    def test_length_ranges_inclusive_and_time_allowance(self):
        for level, edges in {"A1": (1, 60, 100, 150, 250), "A2": (50, 100, 200, 300, 500),
                             "B1": (100, 150, 350, 500, 800), "B2": (150, 250, 500, 800, 1500)}.items():
            lo = edges[0]
            for size, hi in zip(("quick", "normal", "deep", "long"), edges[1:]):
                self.assertEqual(length_bounds(level, size, 120), (lo, hi))
                items = [article(str(n), words=n, level=level) for n in (lo-1, lo, hi, hi+1)]
                result = self.suggest(items, level=level, length=size)
                self.assertCountEqual((r["key"] for r in result), (str(lo), str(hi)))
                self.assertTrue(all(r["fit"] for r in result))
                lo = hi+1
        self.assertEqual(length_bounds("B1", "5", 90), (360, 540))
        for minutes in (3, 5, 10, 20):
            lo, hi = length_bounds("A2", str(minutes), 101)
            self.assertGreaterEqual(lo, minutes*101*.8-1e-9)
            self.assertLessEqual(hi, minutes*101*1.2+1e-9)
        result = self.suggest([article("short", words=359), article("fit", words=451),
                               article("over", words=541)], length="5", speed=90)
        self.assertEqual([(x["key"], x["minutes"]) for x in result], [("fit", 6)])
        self.assertEqual(self.suggest([article("brief", words=18)], speed=300)[0]["minutes"], 1)
        with self.assertRaises(ValueError):
            self.suggest([article("bad")], speed=0)

    def test_strict_intersection_and_fallback_preserves_interests(self):
        items = [article("best"), article("genre", genre="essay"),
                 article("topic", topic="work"), article("short", words=125)]
        result = self.suggest(items, topics=["sea", "life"], genres=["story"], length="normal")
        self.assertEqual([r["key"] for r in result], ["best"])
        self.assertTrue(result[0]["fit"])
        result = self.suggest(items[1:], topics=["sea"], genres=["story"], length="normal")
        self.assertEqual([r["key"] for r in result], ["short"])
        self.assertFalse(result[0]["fit"])
        result = self.suggest(items, topics=["none"], genres=["all"])
        self.assertTrue(result)
        self.assertFalse(any(r["fit"] for r in result))
        self.assertEqual(self.suggest([]), [])

    def test_adjusted_level_and_read_history(self):
        items = [article(level, level=level) for level in ("A1", "A2", "B1", "B2")]
        for params, expected in [({}, "B1"), ({"difficulty": "easy"}, "A2"),
                                 ({"difficulty": "challenge"}, "B2"), ({"bias": -1}, "A2"),
                                 ({"difficulty": "challenge", "bias": -1}, "B1"),
                                 ({"level": "A1", "bias": -1}, "A1")]:
            results = self.suggest(items, **params)
            self.assertEqual(results[0]["key"], expected)
            self.assertEqual([r["key"] for r in results if r["fit"]], [expected])
        self.card("ship", 1, 1)
        options = [article("new"), article("old", "ship")]
        self.assertEqual(self.suggest(options, read={"old"})[0]["key"], "new")
        self.assertEqual(self.suggest(options, anki=False, read={"old", "new"},
                                      ratings={"old": "hard", "new": "right"})[0]["key"], "new")

    def test_partial_when_only_another_level_matches_the_requested_filters(self):
        items = [article("sea", topic="sea", level="B1"), article("food", topic="food", level="B2")]
        result = self.suggest(items, topics=["sea"], length="normal", level="B1", bias=1)
        self.assertEqual([(r["key"], r["fit"]) for r in result], [("sea", False)])
        close = self.suggest(items, topics=["sea"], level="B1", difficulty="easy", bias=1)
        self.assertTrue(close[0]["fit"])

    def test_anki_uses_only_started_cards_and_real_recent_grades(self):
        self.card("ship", 30, 1)
        self.card("island", 2)
        self.card("rope", 31, 1)
        self.card("bucket", 1, 0)
        self.card("window", 1, 1, reps=0)
        self.card("pilot", reps=0)
        self.card("stone", 0, 1)
        for ignored in ("the", "being", "they", "go home", "a boat", "you're", "синий"):
            self.card(ignored, 1, 1)
        items = [article("none", "the being they home boat window pilot"),
                 article("known", "rope bucket stone"), article("recent", "island"),
                 article("mistake", "ships")]
        result = self.suggest(items)
        self.assertEqual([r["key"] for r in result], ["mistake", "recent", "known", "none"])
        self.assertEqual(result[0]["weak"], ["ship"])
        self.assertEqual(result[1]["matches"], ["island"])
        self.assertFalse(result[2]["weak"])
        self.assertFalse(result[3]["matches"])
        self.assertEqual(len(self.queries), 1)

    def test_word_forms_are_conservative_and_deduplicated(self):
        for word in ("Run", "study", "smile", "child", "write", "new", "let", "art", "rain"):
            self.card(word, 2, 1)
        result = self.suggest([article("yes", "running run ran studies smiled children written"),
                               article("no", "news letter party trainer raincoat")])
        self.assertCountEqual(result[0]["matches"], ["run", "study", "smile", "child", "write"])
        self.assertEqual(result[0]["weak"], result[0]["matches"])
        self.assertEqual(result[1]["matches"], [])

    def test_late_grade_does_not_hide_a_recent_lapse_or_duplicate_card(self):
        self.card("water", 1)
        self.card("Water", 4, 1)
        for word in ("camera", "summer", "rain", "pocket", "garden", "fruit", "grass"):
            self.card(word, 2)
        item = article("one", "camera summer rain pocket water garden grass fruit")
        result = self.suggest([item])[0]
        self.assertEqual(len(result["matches"]), 5)
        self.assertEqual(result["matches"][0], "water")
        self.assertEqual(result["weak"], ["water"])

    def test_grammar_and_no_anki_mode(self):
        self.card("train", 1, 1)
        items = [article("walk"), article("ride", "train", grammar=["passive_voice"])]
        result = self.suggest(items, grammar={"passive_voice"}, anki=False)
        self.assertEqual(result[0]["key"], "ride")
        self.assertTrue(result[0]["grammar"])
        self.assertFalse(result[1]["grammar"])
        self.assertFalse(any(r["weak"] or r["matches"] for r in result))
        self.assertEqual(self.queries, [])

    def test_daily_order_is_stable_and_only_one_query_for_two_thousand_items(self):
        self.card("garden", 5, 3)
        items = [article(str(i), "garden") for i in range(2000)]
        before = self.db.total_changes
        result = self.suggest(items)
        self.assertEqual(len(self.queries), 1)
        self.assertEqual(len(result), 5)
        self.assertEqual(result, self.suggest(reversed(items)))
        self.assertNotEqual(result, self.suggest(items, day="2027-02-15"))
        self.assertEqual(self.db.total_changes, before)
        self.assertEqual(len(self.suggest([items[0], items[0]])), 1)

    def test_real_anki_grade_and_undo(self):
        with tempfile.TemporaryDirectory() as tmp, closing(Vocabulary(Path(tmp) / "profile")) as profile:
            state = profile.view()
            word = profile.library.entries[state["card"]["id"]].word.lower()
            items = [article("target", word)]

            def suggestion():
                return rank(profile.library, items, {}, DAY, set(), {})[0]

            self.assertFalse(suggestion()["matches"])
            graded = profile.grade(state["version"], 1)
            self.assertEqual(suggestion()["weak"], [word])
            self.assertEqual(profile.view()["version"], graded["version"])
            profile.undo(graded["version"])
            self.assertFalse(suggestion()["matches"])
