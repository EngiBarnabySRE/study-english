"""Annual rotation, metadata, long reading and personal state."""
from collections import Counter
from contextlib import closing
from datetime import date,timedelta
from pathlib import Path
import tempfile
import unittest

from service.cards import Vocabulary
from service.authored import texts
from service.catalog import TOPICS, WORD, book_part, editions, features, scheduled, stories, tokens
from service.reader_pool import practice


class AnnualTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)

    def test_annual_cycle_and_miniatures(self):
        all_items = stories()
        self.assertEqual(len(all_items),365)
        self.assertEqual(len({s["title"].casefold() for s in all_items.values()}),365)
        self.assertEqual(len({s["parts"][0]["en"] for s in all_items.values()}),365)
        start = date(2027,1,1)
        seq = [scheduled((start+timedelta(days=i)).isoformat(),"all")["key"] for i in range(366)]
        self.assertEqual(seq[-1],seq[0])
        self.assertEqual(set(seq[:-1]),set(all_items))
        self.assertEqual(set(x["topic"] for x in all_items.values()),set(TOPICS)-{"all"})
        for item in all_items.values():
            if item.get("mini"):
                for p in item["parts"]:
                    self.assertTrue(p["ru"].strip())
                    word = p["options"][p["correct"]]
                    self.assertIn(word,p["words"])
                    self.assertEqual(set(p["options"])&tokens(p["en"]),{word})
                    self.assertIn("____",p["q"])

    def test_features(self):
        self.assertEqual(set(a["topic"] for a in features().values()),set(TOPICS)-{"all"})
        self.assertEqual(len({a["title"] for a in features().values()}),24)
        texts = set()
        for item in features().values():
            self.assertIn(item["level"],("B1","B2"))
            self.assertTrue(700<=item["length"]<=900,item["title"])
            self.assertTrue(8<=len(item["glossary"])<=12)
            self.assertEqual(set(item["glossary"]),{w for p in item["parts"] for w in p["words"]})
            self.assertTrue(item["open"].strip())
            self.assertEqual(len(item["questions"]),3)
            for p in item["parts"]:
                self.assertNotIn(p["en"],texts)
                texts.add(p["en"])
            for q in item["questions"]:
                self.assertEqual(len(set(q["options"])),3)
                self.assertIn(q["correct"],range(3))
                self.assertTrue(q["why"].strip())

    def test_feature_answer_save_return_and_isolation(self):
        with closing(Vocabulary(self.root/"mine")) as v:
            read = v.reading
            result = read(dict(action="settings",level="B1",topic="tech",kind="feature"))
            self.assertEqual(result["kind"],"feature")
            self.assertEqual(result["section"],"tech")
            self.assertEqual(len(result["questions"]),3)
            self.assertNotIn("correct",result["questions"][0])
            params = dict(key=result["key"], level="B1")
            for payload in (dict(action="note",note="x"*1501),dict(action="mark",paragraph=True),
                            dict(action="mark",paragraph=1000),dict(action="answer",answers=[1,2])):
                with self.assertRaises(ValueError):
                    read({**payload,**params})
            read(dict(action="note",note="A private note",**params))
            read(dict(action="mark",paragraph=4,**params))
            index=next(i for i,p in enumerate(result["parts"]) if any(x["focus"] for x in p["words"].values()))
            word=next(w for w,x in result["parts"][index]["words"].items() if x["focus"])
            saved=read(dict(action="save",word=word,part=index,**params))
            self.assertTrue(saved["parts"][index]["words"][word]["saved"])
        with closing(Vocabulary(self.root/"other")) as v:
            result=v.reading(dict(action="open",key=params["key"]))
            self.assertEqual((result["note"],result["mark"]),("",-1))
        with closing(Vocabulary(self.root/"mine")) as v:
            result=v.reading()
            self.assertEqual((result["note"],result["mark"]),("A private note",4))
            answers=[q["correct"] for q in features()[result["key"]]["questions"]]
            graded=v.reading(dict(action="answer",answers=answers,**params))
            self.assertEqual((graded["mark"],graded["score"]),(-1,3))
            self.assertEqual(v.reading(dict(action="answer",answers=[0,0,0],**params))["score"],3)
            self.assertEqual(v.dashboard()["daily"]["reading"],1)

    def test_optional_library(self):
        if not editions():
            self.skipTest("Optional local editions absent")
        sizes=Counter()
        seen=set()
        for code,book in editions().items():
            sizes[book["level"]]+=len(book["pages"])
            for index in range(1,len(book["pages"])+1):
                a=book_part(f"book_{code}_{index}")
                text=" ".join(p["en"] for p in a["parts"])
                self.assertTrue(700<=len(WORD.findall(text))<=900,a["key"])
                self.assertNotIn(text,seen)
                seen.add(text)
                self.assertEqual(len(a["questions"]),2)
                for q in a["questions"]:
                    self.assertIn("____",q["q"])
                    self.assertEqual(len(set(q["options"])),3)
                    self.assertIn(q["options"][q["correct"]],q["why"])
        self.assertGreaterEqual(min(sizes["B1"],sizes["B2"]),365)
        with closing(Vocabulary(self.root/"mine")) as v:
            read=v.reading
            read(dict(action="settings",kind="auto",topic="all",level="B1"))
            with v.library.db as db:
                db.executemany("insert into reading_log values(?,?,'B1','[0,0,0]',0)",
                               [("2000-01-01",key) for key in [*texts(),*practice(),*features()]])
            self.assertEqual(read()["kind"],"book")
            self.assertEqual(read()["difficulty"],"B1")
            day=read(dict(action="settings",kind="book",book="railway",topic="all",level="B1"))
            self.assertEqual(day["key"],"book_railway_1")
            self.assertEqual(day["mode"],"book")
            with self.assertRaises(ValueError):
                read(dict(action="open", key="book_railway_9999"))
            params=dict(key="book_railway_2",level="B1")
            read(dict(action="mark",paragraph=2,**params))
            self.assertEqual(read()["mark"],2)
        with closing(Vocabulary(self.root/"mine")) as v:
            read=v.reading
            self.assertEqual(read()["key"],"book_railway_2")
            read(dict(action="answer",answers=[0,1],**params))
            self.assertEqual(read()["key"],"book_railway_3")
            self.assertEqual(read()["mark"],-1)
            self.assertEqual(read(dict(action="open",key="book_railway_2"))["answers"],[0,1])
