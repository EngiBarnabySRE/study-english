"""Exercise upgrades with disposable profiles, without relying on a private seed."""
from contextlib import closing
import gzip
import json
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from service import frequency
from service.cards import Vocabulary
from service.library import normal, VERBS, VERB_TERMS, PHRASAL


def sample(word):
    return dict(word=word, front=f"Can you see the <b>{word}</b>?",
                back=f"<b>{word}</b> — перевод", tags=["sample::extra"])


def select(v, key):
    return v.edit_set(v.view()["version"], "study", key)["state"]


def queued(v):
    cards = v.col.sched.get_queued_cards(fetch_limit=50).cards
    return [normal(v.library.entries[item.card.id].word) for item in cards if not item.card.reps]


class FrequencyTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        root = Path(tmp.name)
        self.path = root / "profile"
        self.archive = root / "vocabulary.json.gz"
        self.enterContext(patch.object(frequency, "ARCHIVE", self.archive))
        self.addCleanup(frequency._read.cache_clear)
        self.ranks = {"warm": 60, "walk": 50, "late": 40, "close": 30, "pocket": 1_000_000,
                      "pizza": 10, "tea": 20, "green tea": 1, "pear": 2}

    def pack(self):
        cards = [sample(w) for w in ("tea", "green tea", "pizza", "PIZZA", "kumquat")]
        with gzip.open(self.archive, "wt", encoding="utf8") as output:
            json.dump(dict(cards=cards, ranks=self.ranks), output, ensure_ascii=False)

    def test_missing_archive_demo_and_other_collections_keep_order(self):
        with patch.object(frequency, "MIN_SEED", 5), closing(Vocabulary(self.path)) as v:
            original = v.col.db.all("select id, due from cards order by id")
            self.assertEqual(queued(v)[0], "warm")
        self.pack()
        with closing(Vocabulary(self.path)) as v:
            self.assertEqual(v.col.db.all("select id, due from cards order by id"), original)
        # A large enough library with too few matching distinct terms is unrelated.
        self.ranks.pop("warm")
        self.pack()
        with patch.object(frequency, "MIN_SEED", 5), closing(Vocabulary(self.path)) as v:
            self.assertEqual(v.col.db.all("select id, due from cards order by id"), original)
            self.assertNotIn("pizza", v.library.first)

    @patch.object(frequency, "MIN_SEED", 5)
    def test_order_in_sets_addition_undo_and_idempotence(self):
        with closing(Vocabulary(self.path, limit=20)) as v:
            v.add(v.view()["version"], "Tea tastes good.", "Tea", "мой перевод")
            tea = v.library.first["tea"]
            before = v.detail(tea)
            original_size = v.col.card_count()
            self.pack()
            with patch.object(v.col, "add_notes", wraps=v.col.add_notes) as batch:
                v.library.refresh()
                batch.assert_called_once()
                self.assertEqual(len(batch.call_args.args[0]), 3)
            self.assertEqual(v.detail(tea), before)
            self.assertEqual(v.col.card_count(), original_size + 3)
            self.assertEqual(v.col.get_card(v.library.first["pizza"]).note().tags, ["sample::extra"])
            self.assertEqual(queued(v)[:6], ["pizza", "tea", "close", "late", "walk", "warm"])
            self.assertEqual(set(queued(v)[6:9]), {"pocket", "green tea", "kumquat"})
            dialogs = set(v.library.dialogs.values())
            self.assertTrue(all(item.card.id in dialogs for item in
                                v.col.sched.get_queued_cards(fetch_limit=20).cards[9:]))
            state = select(v, "food")
            self.assertEqual(queued(v), ["pizza", "tea"])
            after = v.grade(state["version"], 4)
            self.assertEqual(queued(v), ["tea"])
            restored = v.undo(after["version"])
            self.assertEqual(restored["counts"], state["counts"])
            self.assertEqual(restored["card"]["id"], state["card"]["id"])
            key = v.edit_set(restored["version"], "create", name="Личное", cid=tea)["key"]
            state = select(v, key)
            state = v.add(state["version"], "I like this pear.", "pear", "груша")
            self.assertEqual(queued(v), ["pear", "tea"])
            restored = v.undo(v.grade(state["version"], 4)["version"])
            self.assertEqual(restored["card"]["id"], v.library.first["pear"])
            self.assertEqual(len(v.library.groups[key][2]), 2)
            positions = v.col.db.all("select id, due from cards order by id")
            with patch.object(v.col, "add_notes") as add, patch.object(v.col.sched, "reposition_new_cards") as sort:
                v.library.refresh()
                add.assert_not_called()
                sort.assert_not_called()

        with closing(Vocabulary(self.path)) as v:
            self.assertEqual(v.library.active, key)
            self.assertEqual(queued(v), ["pear", "tea"])
            self.assertEqual(v.col.db.all("select id, due from cards order by id"), positions)
            self.assertEqual(v.detail(tea), before)
            self.assertEqual(v.col.card_count(), original_size + 4)

    @patch.object(frequency, "MIN_SEED", 5)
    def test_collision_repaired_without_moving_other_deck(self):
        self.pack()
        with closing(Vocabulary(self.path)) as v:
            c = v.col
            other = c.decks.id("Separate deck")
            note = c.new_note(c.models.get(c.db.scalar("select mid from notes limit 1")))
            note["Front"], note["Back"] = "Other", "<b>other</b>"
            c.add_note(note, other)
            unrelated = c.db.all("select * from cards where did=?", other)
            first, second = (v.library.first[w] for w in ("pizza", "tea"))
            # A restored profile can have duplicate positions in the correct ID order.
            c.sched.reposition_new_cards([first], 2, 1, False, False)
            self.assertEqual(c.get_card(first).due, c.get_card(second).due)
            v.library.refresh()
            self.assertLess(c.get_card(first).due, c.get_card(second).due)
            self.assertEqual(c.db.all("select * from cards where did=?", other), unrelated)

    @patch.object(frequency, "MIN_SEED", 5)
    def test_old_selected_profile_keeps_reviews_fsrs_and_hidden_cards(self):
        def history(col):
            return (col.db.all("select * from cards where queue<>0 or type<>0 or reps>0 order by id"),
                    col.db.all("select * from revlog order by id"), col.get_config("fsrs"))

        with closing(Vocabulary(self.path, limit=5)) as v:
            first = select(v, "all")
            review = first["card"]["id"]
            second = v.grade(first["version"], 4)
            v.grade(second["version"], 1)
            v.col.sched.set_due_date([review], "0")
            v.col.sched.suspend_cards([v.library.first["close"]])
            v.col.sched.bury_cards([v.library.first["pocket"]])
            select(v, "agree")
            before = history(v.col)
            self.assertTrue(before[-1])
            self.assertEqual(len(before[0]), 4)
            with v.library.db:
                v.library.db.execute("drop table preferences")

        self.pack()
        with closing(Vocabulary(self.path)) as v:
            self.assertEqual(history(v.col), before)
            self.assertEqual(v.library.active, "agree")
            self.assertFalse(v.library.needs_choice)
            state = select(v, "food")
            self.assertEqual(state["counts"][0], 2)
            ids = [item.card.id for item in v.col.sched.get_queued_cards(fetch_limit=20).cards]
            self.assertIn(review, ids)
            self.assertEqual(queued(v), ["pizza", "tea"])
            self.assertEqual(select(v, "all")["counts"][0], 3)

    @patch.object(frequency, "MIN_SEED", 5)
    def test_new_text_reaches_old_cards_and_keeps_answers(self):
        def write(meaning, example):
            cards = [dict(sample(w), tags=["engitutor_core"]) for w in ("pizza", "tea", "kumquat")]
            cards[0].update(front=example, back=f"<b>pizza</b> — {meaning}")
            with gzip.open(self.archive, "wt", encoding="utf8") as output:
                json.dump(dict(cards=cards, ranks=self.ranks), output, ensure_ascii=False)
            frequency._read.cache_clear()

        write("пицца", "I like <b>pizza</b>.")
        with closing(Vocabulary(self.path)) as v:
            pizza = v.library.first["pizza"]
            key = v.edit_set(v.view()["version"], "create", name="Еда", cid=pizza)["key"]
            state = select(v, key)
            self.assertEqual(state["card"]["id"], pizza)
            v.grade(state["version"], 3)
            v.add(v.view()["version"], "I had pear juice.", "pear juice", "мой перевод")
            personal = v.detail(v.library.first["pear juice"])
            chosen = set(v.library.groups[key][2])
            self.assertIn(pizza, chosen)
            rows = v.col.db.all("select * from cards order by id")
            log = v.col.db.all("select * from revlog order by id")
            self.assertTrue(log)

        write("пицца; кусок пиццы", "We ordered a <b>pizza</b> for dinner.")
        for _ in range(2):
            with closing(Vocabulary(self.path)) as v:
                self.assertEqual(v.library.first["pizza"], pizza)
                self.assertIn("кусок пиццы", v.detail(pizza)["back"])
                self.assertIn("ordered", v.library.entries[pizza].front)
                self.assertEqual(v.library.groups[key][2], chosen)
                self.assertEqual(v.detail(v.library.first["pear juice"]), personal)
                self.assertEqual(v.col.db.all("select * from cards order by id"), rows)
                self.assertEqual(v.col.db.all("select * from revlog order by id"), log)
                with patch.object(v.col, "update_notes") as update:
                    v.library.refresh()
                    update.assert_not_called()


class PackagedVocabularyTest(unittest.TestCase):
    def test_variant_upgrade_and_export(self):
        seed = Path(os.getenv("TEST_SEED", ""))
        if not seed.is_file() or not frequency.ARCHIVE.is_file():
            self.skipTest("Requires TEST_SEED and the packaged vocabulary")
        with gzip.open(frequency.ARCHIVE, "rt", encoding="utf8") as stream:
            pack = json.load(stream)
        additions = pack["cards"][1736:]
        self.assertEqual(len(additions), 123)
        from service.drills import TRANSLATIONS
        from service.library import plain
        from anki.collection import Collection, ImportAnkiPackageRequest, ImportAnkiPackageOptions
        for item in additions:
            self.assertIn(TRANSLATIONS[plain(item["front"])], item["back"])
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            path = root / "profile"
            legacy = root / "before.json.gz"
            with gzip.open(legacy, "wt", encoding="utf8") as output:
                added = {c["word"] for c in additions}
                json.dump(dict(cards=pack["cards"][:1736],
                               ranks={w:r for w,r in pack["ranks"].items() if w not in added}),output)
            with patch.object(frequency, "ARCHIVE", legacy), closing(Vocabulary(path, seed)) as v:
                self.assertEqual(v.view()["headings"],7377)
                a,b = [i for i,e in v.library.entries.items() if normal(e.word)=="roll back"]
                key = v.library.edit("create","","My words",a,None)
                v.library.edit("membership",key,"",b,True)
                state = select(v,key)
                first = state["card"]["id"]
                state = v.grade(state["version"],3)
                second = state["card"]["id"]
                self.assertNotEqual(first,second)
                v.grade(state["version"],4)
                # Make the second variant the most studied one.
                card = v.col.get_card(second)
                card.reps += 1
                v.col.update_card(card)
                fields = "select reps,ivl,due,data from cards where id=?"
                before = [v.col.db.first(fields, i) for i in (first,second)]
                history = v.col.db.all("select * from revlog order by id")
                v.drills.daily()
                with v.library.db as db:
                    db.execute("insert into drill_errors values('reverse',?)",(first,))
                    db.execute("insert into drill_session values(1,?)",
                               (json.dumps({"questions":[{"mode":"reverse","cid":first}]}),))
            for _ in range(2):
                with closing(Vocabulary(path)) as v:
                    lib = v.library
                    state = v.view()
                    self.assertEqual((state["total"],state["headings"],state["seen"]), (7500,7500,1))
                    self.assertEqual(lib.archived[first],second)
                    self.assertEqual(lib.groups[key][2],{second})
                    self.assertEqual(lib.first["roll back"],second)
                    self.assertIn("Другой пример",v.detail(second)["back"])
                    self.assertEqual(v.col.get_card(first).queue,-1)
                    self.assertEqual(v.drills._load()["questions"][0]["cid"],second)
                    self.assertEqual(v.drills._errors(),[("reverse",second)])
                    self.assertEqual([v.col.db.first(fields,i) for i in (first,second)],before)
                    self.assertEqual(v.col.db.all("select * from revlog order by id"),history)
                    with self.assertRaisesRegex(ValueError,"уже есть"):
                        v.add(state["version"],"Please ROLL BACK now.", "ROLL BACK","откатить")
                    target = root / "active.apkg"
                    target.write_bytes(v.export())
            with closing(Collection(str(root / "export.anki2"))) as check:
                check.import_anki_package(ImportAnkiPackageRequest(
                    package_path=str(target),options=ImportAnkiPackageOptions(with_scheduling=True)))
                self.assertEqual(check.card_count(),7500)

    def test_real_seed_and_pack(self):
        seed = Path(os.getenv("TEST_SEED", ""))
        if not seed.is_file() or not frequency.ARCHIVE.is_file():
            self.skipTest("Requires TEST_SEED and the packaged vocabulary")
        with gzip.open(frequency.ARCHIVE, "rt", encoding="utf8") as stream:
            ranks = json.load(stream)["ranks"]
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "profile"
            with closing(Vocabulary(path, seed, limit=8)) as v:
                words = {cid: normal(e.word) for cid, e in v.library.entries.items()}
                dialogs = set(v.library.dialogs.values())
                state = v.view()
                self.assertEqual((state["total"],state["headings"],state["leveled"]), (7500,7500,7500))
                self.assertEqual(len({word for cid, word in words.items() if cid not in dialogs}), 7278 + len(VERBS))
                self.assertEqual(len({normal(e.front) for e in v.library.entries.values()}),7500)
                self.assertEqual(len(v.library.archived),123)
                self.assertEqual(state["main_count"],7500-len(VERB_TERMS))
                self.assertEqual(v.browse("catalog","page")["results"][0]["level"],"C1")
                mixed = [item for key,(_,_,ids) in v.library.groups.items() if key.startswith("mix_") for item in ids]
                self.assertCountEqual(mixed,words.keys())
                from service.telegram import set_list
                for tab, target in (("levels","level_c2"), ("levels_all","mix_c2")):
                    view = set_list(state,v.library.groups_view(),tab)
                    buttons = [b for line in view["reply_markup"].inline_keyboard for b in line]
                    self.assertTrue(any(b.callback_data.endswith(target) for b in buttons))
                    self.assertTrue(any("С выражениями" in b.text for b in buttons))
                    self.assertTrue(all(len(b.callback_data.encode()) <= 64 for b in buttons))
                self.assertEqual(len(v.library.groups[PHRASAL][2]), len(VERB_TERMS))
                self.assertFalse({cid for cid, w in words.items() if w in VERB_TERMS} & v.library.groups["all"][2])
                self.assertIn("two hours", v.library.entries[v.library.first["take"]].front)
                positions = v.col.db.all("select id, due from cards where queue=0 order by due, id")
                self.assertEqual(len(positions), 7278 + len(dialogs) + len(VERBS))
                self.assertEqual(len({pos for _, pos in positions}), len(positions))
                self.assertEqual({cid for cid, _ in positions[-len(dialogs):]}, dialogs)
                order = [ranks.get(words[cid], 1_000_000) if " " not in words[cid] else 1_000_000
                         for cid, _ in positions if cid not in dialogs]
                self.assertEqual(order, sorted(order))
                for key, (_, _, ids) in v.library.groups.items():
                    with self.subTest(key=key):
                        select(v, key)
                        expected = [words[cid] for cid, _ in positions if cid in ids][:8]
                        self.assertEqual(queued(v), expected)
            with closing(Vocabulary(path)) as v:
                self.assertEqual(v.col.db.all("select id, due from cards where queue=0 order by due, id"), positions)

    def test_advanced_upgrade_preserves_history_and_personal_examples(self):
        seed = Path(os.getenv("TEST_SEED", ""))
        if not seed.is_file() or not frequency.ARCHIVE.is_file():
            self.skipTest("Requires TEST_SEED and the packaged vocabulary")
        with gzip.open(frequency.ARCHIVE, "rt", encoding="utf8") as stream:
            pack = json.load(stream)
        extra = [c for c in pack["cards"] if "batch_62_2026-12-17" in c["tags"]]
        self.assertEqual(len(extra), 155)
        old = pack["cards"][:1581]
        self.assertEqual(len(old), 1581)
        words = {c["word"] for c in extra}
        self.assertEqual(len(words), 155)
        from service.drills import TRANSLATIONS
        from service.library import LEVELS, plain
        self.assertTrue(words <= set(LEVELS["level_c1"] + LEVELS["level_c2"]))
        for item in extra:
            with self.subTest(word=item["word"]):
                self.assertIn(TRANSLATIONS[plain(item["front"])], item["back"])
                self.assertGreaterEqual(item["back"].count("•"), 3)
                self.assertIn("<b>" + item["word"] + "</b>", item["back"])

        def history(v, cid):
            return (v.col.db.first("select type,queue,ivl,reps,due,data from cards where id=?",cid),
                    v.col.db.all("select * from revlog order by id"))

        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "profile"
            legacy = Path(tmp) / "legacy.json.gz"
            with gzip.open(legacy, "wt", encoding="utf8") as output:
                added = {c["word"] for c in pack["cards"][1581:]}
                json.dump(dict(cards=old, ranks={w:r for w,r in pack["ranks"].items() if w not in added}),output)
            with patch.object(frequency, "ARCHIVE", legacy), closing(Vocabulary(path, seed, limit=6)) as v:
                self.assertEqual(v.view()["total"],7345)
                state = select(v, "level_b1")
                cid = state["card"]["id"]
                result = v.grade(state["version"],4)
                v.add(result["version"],"I enjoy nostalgia in films.", "nostalgia", "личный пример")
                personal = v.library.first["nostalgia"]
                before = history(v, cid)
            for _ in range(2):
                with closing(Vocabulary(path)) as v:
                    state = v.view()
                    self.assertEqual((state["total"],state["seen"],state["daily"]), (7500,1,6))
                    self.assertEqual(state["active"],"level_b1")
                    self.assertEqual(history(v, cid),before)
                    self.assertIn(personal,v.library.groups["level_c2"][2])
                    self.assertIn("личный пример",v.detail(personal)["back"])
                    self.assertTrue(words <= v.library.first.keys())
