"""Catalogue completeness and integration with the live per-profile Anki collection."""
from contextlib import closing
from hashlib import sha256
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from fastapi.testclient import TestClient

from service.cards import Vocabulary
from service.catalog import LEVELS, ROOT, get_article, sections
from service.main import Settings, create
from service.personal import BOUNDS
from service.reader_pool import SUBJECTS, GENRES, index, extra


class PlanTest(unittest.TestCase):
    def setUp(self):
        tmp=TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root=Path(tmp.name)

    def test_complete_catalogue(self):
        if not (ROOT/"reader.json.gz").is_file():
            self.skipTest("Run tools/import_reading.py for the extended catalogue")
        entries=index("B1")
        self.assertEqual(len(entries),2000)
        self.assertEqual(len(set(x["title"].strip().casefold() for x in entries.values())),2000)
        self.assertEqual(len(extra()),1611)
        self.assertEqual({x["topic"] for x in entries.values()},set(SUBJECTS)-{"all"})
        self.assertEqual({x["genre"] for x in entries.values()},set(GENRES)-{"book"})
        signatures=set()
        for key,item in entries.items():
            with self.subTest(key=key):
                self.assertFalse(key.startswith("book_"))
                self.assertIn(item["level"],LEVELS)
                article=get_article(key)
                parts=sections(article,"B1")
                body=" ".join(p["en"] for p in parts)
                signatures.add(sha256(" ".join(body.casefold().split()).encode()).digest())
                if key.startswith(("ss_","wiki_")):
                    self.assertTrue(article["source"]["url"].startswith("https://"))
                    self.assertIn(article["source"]["license"],("MIT","CC BY-SA 4.0"))
                if key in extra():
                    self.assertEqual(len(article["questions"]),2)
                    for q in article["questions"]:
                        self.assertEqual(len(set(q["options"])),3)
                        self.assertIn(q["correct"],range(3))
                        self.assertTrue(q["why"] and q["q"])
        self.assertEqual(len(signatures),2000)
        for level,bands in BOUNDS.items():
            for low,high in bands:
                self.assertTrue(any(i["level"]==level and low<=i["words"]<=high for i in entries.values()))

    def test_level_update_and_search(self):
        with TestClient(create(Settings(self.root,"","",frozenset(),demo=True))) as c:
            self.assertEqual(c.get("/api/reading/license").status_code,200)
            def post(**body):
                response=c.post("/api/reading",json=body)
                self.assertEqual(response.status_code,200,response.text[:100])
                return response.json()
            first=c.get("/api/reading").json()
            settings=dict(first["plan"],length="normal",topics=["career","tech"],
                          genres=["email","article"],speed=85,level="A2",anki=False)
            result=post(action="plan",plan=settings)
            self.assertEqual(result["mode"],"personal")
            self.assertEqual(result["plan"],settings)
            self.assertFalse(result["matches"])
            library=post(action="browse")
            self.assertEqual(library["total"],first["count"])
            self.assertEqual(len(library["items"]),24)
            page2=post(action="browse",offset=24)
            self.assertTrue(set(x["key"] for x in page2["items"]).isdisjoint(
                x["key"] for x in library["items"]))
            other=post(action="level",level="B2")
            self.assertEqual(other["plan"],dict(settings,level="B2"))
            self.assertEqual(c.get("/api/today").json()["reading"]["key"],other["key"])
            self.assertEqual(c.get("/api/reading").json()["key"],other["key"])
            self.assertTrue(all(not s["matches"] and not s["weak"] for s in other["suggestions"]))
            self.assertEqual(post(action="browse",length="5")["bounds"],[340,510])
            subset=post(action="browse",topic="career",level="A2")
            self.assertGreater(subset["total"],0)
            self.assertTrue(all(x["topic"]=="career" and x["level"]=="A2" for x in subset["items"]))
            for args in [dict(speed=10),dict(speed=True),dict(anki=1),dict(length="120"),
                         dict(topics=[[]]),dict(topics=["unknown"]),dict(genres="email")]:
                self.assertEqual(c.post("/api/reading",json=dict(action="plan",plan={**settings,**args})).status_code,422)
            for args in [dict(level="Z"),dict(length=[]),dict(query=["one"]),dict(unread=0),dict(offset=True)]:
                self.assertEqual(c.post("/api/reading",json=dict(action="browse",**args)).status_code,422)
            self.assertEqual(c.get("/api/reading").json()["plan"],other["plan"])

    def test_feedback_and_history_are_private(self):
        with closing(Vocabulary(self.root/"one")) as v:
            read=v.reading
            a=read(dict(action="level",level="B1"))
            prefs=dict(a["plan"],topics=["career"],difficulty="comfort",length="any")
            a=read(dict(action="plan",plan=prefs))
            first_key=a["key"]
            keys=[x["key"] for x in a["suggestions"]][:2]
            self.assertEqual(len(keys),2)
            with self.assertRaises(ValueError):
                read(dict(action="rate",level="B1",key=keys[0],rating="easy"))
            for key in keys:
                page=read(dict(action="open",key=key))
                self.assertTrue(all("correct" not in q for q in page["questions"]))
                params=dict(key=key,level="B1")
                read(dict(action="mark",paragraph=0,**params))
                self.assertEqual(read(dict(action="browse",bookmarked=True))["total"],1)
                read(dict(action="answer",answers=[0]*len(page["questions"]),**params))
                rated=read(dict(action="rate",rating="hard",**params))
                self.assertEqual(rated["key"],key)
                self.assertEqual(rated["rating"],"hard")
                self.assertEqual(read(dict(action="browse",bookmarked=True))["total"],0)
            self.assertEqual(rated["plan"]["bias"],-1)
            self.assertEqual(read()["key"],first_key)
            self.assertEqual(v.dashboard()["daily"]["reading"],2)
            self.assertEqual(v.view()["seen"],0)
        with closing(Vocabulary(self.root/"one")) as v:
            self.assertEqual(v.reading()["plan"]["bias"],-1)
            self.assertEqual(v.reading(dict(action="rate",level="B1",key=keys[0],rating="right"))["plan"]["bias"],0)
        with closing(Vocabulary(self.root/"two")) as v:
            self.assertEqual(v.reading()["plan"]["topics"],[])
            self.assertIsNone(v.reading(dict(action="open",key=keys[0]))["rating"])

    def test_real_grade_and_undo_refresh_recommendations(self):
        with closing(Vocabulary(self.root/"one")) as v:
            read=v.reading
            before=read()
            self.assertTrue(all(not s["matches"] for s in before["suggestions"]))
            state=v.view()
            target=v.library.entries[state["card"]["id"]].word
            v.grade(state["version"],1)
            self.assertTrue(any(target in s["weak"] for s in read()["suggestions"]))
            v.undo(v.view()["version"])
            self.assertTrue(all(not s["matches"] for s in read()["suggestions"]))
