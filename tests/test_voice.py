"""Recordings are found by text and are served without touching a learner's profile."""
import json
from pathlib import Path
import tempfile
import unittest

from fastapi.testclient import TestClient

from service import coursebook, voice
from service.main import Settings, create


class VoiceTest(unittest.TestCase):
    def setUp(self):
        self.folder = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.addCleanup(voice.load)

    def record(self, *texts):
        names = {}
        for text in texts:
            name = voice.name(text)
            (self.folder / name).parent.mkdir(exist_ok=True)
            (self.folder / name).write_bytes(b"ID3" + text.encode() * 40)
            names[name] = 1.5
        (self.folder / "index.json").write_text(json.dumps(names))
        voice.load(self.folder)

    def test_one_recording_for_all_spellings_of_a_phrase(self):
        self.assertIsNone(voice.find("It's warm."))
        self.assertFalse(voice.ready())
        self.record("It's [warm].")
        self.assertTrue(voice.ready())
        for text in ("It's warm.", "It’s  [warm].", " It's warm. "):
            self.assertRegex(voice.find(text), r"^/audio/[0-9a-f]{2}/[0-9a-f]{14}\.mp3$")
        self.assertIsNone(voice.find("It's cold."))
        voice.load(self.folder / "missing")
        self.assertFalse(voice.ready())

    def test_a_new_take_has_a_new_address(self):
        self.record("Fast.")
        plain = voice.find("Fast.")
        key = voice.name("Fast.")
        for mark in ("1a2b3c4d", "5e6f7a8b"):
            (self.folder / "index.json").write_text(json.dumps({key: [.8, mark]}))
            voice.load(self.folder)
            self.assertEqual(voice.find("Fast."), f"{plain}?v={mark}")
        with tempfile.TemporaryDirectory() as data:
            with TestClient(create(Settings(Path(data), "", "", frozenset(), demo=True))) as client:
                self.assertEqual(client.get(voice.find("Fast.")).status_code, 200)

    def test_options_of_a_task_are_not_announced(self):
        self.record("He is here.", "They are here.")
        found = voice.heard({"example": "He is here.", "note": "Он здесь.", "nested": [{"line": "They are here."}],
                             "options": ["He is here."], "number": 5})
        self.assertEqual(set(found), {"He is here.", "They are here."})
        self.assertEqual(voice.heard({"task": {"options": ["They are here."]}, "choices": ["He is here."]}), {})

    def test_api(self):
        guide = coursebook.guide("A101")
        phrase = guide["panels"][0]["examples"][0]["english"]
        word = "The next bus is already late."
        self.record(phrase, word)
        with tempfile.TemporaryDirectory() as data:
            settings = Settings(Path(data), "", "", frozenset(), demo=True)
            with TestClient(create(settings)) as client:
                path = voice.find(phrase)
                res = client.get(path)
                self.assertEqual((res.status_code, res.headers["content-type"]), (200, "audio/mpeg"))
                self.assertIn("immutable", res.headers["cache-control"])
                self.assertEqual(res.headers["x-content-type-options"], "nosniff")
                # iPhones ask for a part of the file first.
                part = client.get(path, headers={"Range": "bytes=0-1"})
                self.assertEqual((part.status_code, part.content), (206, b"ID"))
                for bad in ("/audio/00/00000000000000.mp3", "/audio/index.json", "/audio/..%2findex.json/x",
                            "/audio/x/..%2f..%2findex.json"):
                    res = client.get(bad)
                    self.assertEqual(res.status_code, 404, bad)
                    self.assertEqual(res.headers["cache-control"], "no-store")
                lesson = client.post("/api/grammar", json={"action": "course_guide", "key": "A101"}).json()
                self.assertEqual(lesson["voice"][phrase], path)
                self.assertEqual(client.get("/api/reading").json()["voice"], {})
                state = client.get("/api/vocabulary").json()
                self.assertEqual((state["sound"], state["autoplay"]), (True, False))
                self.assertIn("audio", state["card"])
                self.assertEqual(client.post("/api/vocabulary/autoplay", json={"enabled": True}).json(), {"autoplay": True})
                self.assertEqual(client.post("/api/vocabulary/autoplay", json={"enabled": 1}).status_code, 422)
                after = client.get("/api/vocabulary").json()
                self.assertTrue(after["autoplay"])
                self.assertEqual(after["version"], state["version"])
                self.assertTrue(client.get("/api/today").json()["state"]["autoplay"])


if __name__ == "__main__":
    unittest.main()
