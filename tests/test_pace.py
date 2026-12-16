from contextlib import closing
from datetime import date, timedelta
from pathlib import Path
import random
import struct
import tempfile
import unittest
from unittest.mock import patch

from fastapi.testclient import TestClient

from service.cards import Vocabulary
from service.main import Settings, create
from service.pace import Personalizer


def add_history(c):
    rng = random.Random(22)
    rows = []
    for i in range(150):
        n = c.new_note(c.models.current())
        n.fields = ["item " + str(i), "meaning"]
        c.add_note(n, c.decks.selected())
        cid = c.db.scalar("select id from cards where nid=?", n.id)
        prev = 0
        for j, k in enumerate([50, 49, 46, 40, 32, 20, 10, 2]):
            rating = rng.choices([1, 2, 3, 4], [1, 2, 6, 1])[0]
            ivl = [1, 3, 6, 8, 12, 10, 8, 13][j]
            stamp = (c.sched.day_cutoff - k * 86400 + 101 * i) * 1000
            rows.append((stamp, cid, -1, rating, ivl, prev, 2500, 4000, int(j > 0)))
            prev = ivl
    c.db.executemany("insert into revlog values (?,?,?,?,?,?,?,?,?)", rows)


class PaceTest(unittest.TestCase):
    def setUp(self):
        home = tempfile.TemporaryDirectory()
        self.addCleanup(home.cleanup)
        self.root = Path(home.name).resolve()
        self.folder = self.root / "demo" / "1" / "vocabulary"
        self.settings = Settings(self.root, "", "", frozenset(), True)

    def test_http_modes_preserve_settings_and_check_version(self):
        with TestClient(create(self.settings)) as client:
            def send(**fields):
                return client.post("/api/vocabulary/pace", json={**command, **fields})
            s = client.get("/api/today").json()["state"]
            self.assertTrue(s["pace"]["auto"])
            self.assertEqual(s["pace"]["mode"], "standard")
            command = dict(mode="calm", number=3, auto=False, version=s["version"])
            for values in (dict(number=5), dict(auto=0), dict(mode="invalid"), dict(number=True),
                           dict(mode="custom", number=101), dict(mode="custom", number=-1)):
                self.assertEqual(send(**values).status_code, 422)
            saved = send().json()
            self.assertEqual(saved["daily"], 3)
            self.assertEqual(saved["pace"]["mode"], "calm")
            self.assertFalse(saved["pace"]["auto"])
            self.assertEqual(send().status_code, 409)
            command["version"] = saved["version"]
            res = send(mode="intensive", number=10).json()
            self.assertEqual(res["daily"], 10)
            self.assertEqual(res["pace"]["mode"], "intensive")
            paused = client.post("/api/vocabulary/limit", json={"number":0,"version":res["version"]}).json()
            self.assertFalse(paused["pace"]["auto"])
            self.assertEqual(paused["pace"]["mode"], "custom")
        with TestClient(create(self.settings)) as client:
            s = client.get("/api/vocabulary").json()
            self.assertFalse(s["pace"]["auto"])
            self.assertEqual(s["daily"], 0)
            self.assertEqual(s["pace"]["suggested"], 0)

    def test_imported_preset_never_fits_or_resets_on_limit(self):
        with closing(Vocabulary(self.folder)) as v:
            v.set_pace(v.view()["version"], "standard", 5, True)
            conf = v.pace.config()
            conf["desiredRetention"] = 0.92
            conf["rev"].update(maxIvl=260, perDay=500)
            conf["fsrsParams6"] = [0.21, 1.29, 2.30, 8.29, 6.4, 0.83, 3.01, 0.01,
                                   1.87, 0.16, 0.79, 1.48, 0.06, 0.26, 1.65, 0.6, 1.87,
                                   0.54, 0.09, 0.12, 0.15]
            v.col.decks.update_config(conf)
            before = v.pace.config()
            add_history(v.col)
        with TestClient(create(self.settings)) as client:
            s = client.get("/api/today").json()["state"]
            self.assertFalse(s["pace"]["auto"])
            self.assertTrue(s["pace"]["personal"])
            self.assertEqual(s["pace"]["retention"], 92)
            self.assertFalse(client.app.state.profiles.personalizer.jobs)
            res = client.post("/api/vocabulary/limit", json={"number":11,"version":s["version"]}).json()
            self.assertFalse(res["pace"]["auto"])
        with closing(Vocabulary(self.folder)) as v:
            conf = v.pace.config()
            self.assertEqual(conf["rev"], before["rev"])
            self.assertEqual(conf["desiredRetention"], before["desiredRetention"])
            self.assertEqual(conf["fsrsParams6"], before["fsrsParams6"])
            self.assertEqual(conf["new"]["perDay"], 11)

    def test_native_background_fit_isolated_persistent_and_due_dates_unchanged(self):
        with closing(Vocabulary(self.folder)) as v:
            add_history(v.col)
            cards = v.col.db.all("select id, reps, ivl, due, data from cards order by id")
        with TestClient(create(self.settings)) as client:
            state = client.get("/api/today").json()["state"]
            self.assertTrue(state["pace"]["auto"])
            self.assertFalse(state["pace"]["personal"])
            runner = client.app.state.profiles.personalizer
            job, future = runner.jobs[self.folder]
            self.assertEqual(job.count, 1050)
            status, weights = future.result(timeout=60)
            self.assertEqual(status, "updated")
            self.assertEqual(len(weights), 21)
            fitted = client.get("/api/vocabulary").json()
            self.assertTrue(fitted["pace"]["personal"])
            self.assertEqual(fitted["pace"]["progress"], 0)
            self.assertEqual(fitted["daily"], state["daily"])
            self.assertNotEqual(fitted["version"], state["version"])
            self.assertFalse(runner.jobs)
        with closing(Vocabulary(self.folder)) as v:
            self.assertEqual(v.col.db.all("select id, reps, ivl, due, data from cards order by id"), cards)
            self.assertEqual(v.col.db.scalar("select count(*) from revlog"), 1200)
            # Backend protobuf uses float32. Anki's config JSON prints the shortest
            # decimal roundtrip, while Python expands protobuf values to float64.
            self.assertEqual(struct.pack("<21f", *v.pace.config()["fsrsParams6"]),
                             struct.pack("<21f", *weights))
            self.assertTrue(v.pace.auto)
            self.assertIsNone(v.pace.plan())
            v.pace.measured -= 100
            self.assertIsNone(v.pace.plan())
            v.pace.last = (date.fromisoformat(v.pace.today)-timedelta(days=30)).isoformat()
            self.assertIsNotNone(v.pace.plan())
        with closing(Vocabulary(self.root / "other")) as v:
            self.assertFalse(v.view()["pace"]["personal"])
            self.assertEqual(v.view()["pace"]["progress"], 0)

    def test_opt_out_cancels_application_and_undo_stays_available(self):
        runner = Personalizer()
        self.addCleanup(runner.close)
        with closing(Vocabulary(self.folder)) as v:
            add_history(v.col)
            with patch("service.pace.calculate", return_value=("updated", (0.5,)*21)):
                runner.check(self.folder, v)
                runner.jobs[self.folder][1].result(timeout=5)
            s = v.grade(v.view()["version"], 4)
            runner.check(self.folder, v)
            self.assertTrue(v.can_undo)
            v.undo(s["version"])
            v.set_pace(v.version, "custom", 5, False)
            runner.check(self.folder, v)
            self.assertFalse(runner.jobs)
            self.assertEqual(v.pace.config()["fsrsParams6"], [])
            self.assertIsNone(v.pace.last)

    def test_failure_preserves_old_parameters(self):
        runner = Personalizer()
        self.addCleanup(runner.close)
        with closing(Vocabulary(self.folder)) as v:
            add_history(v.col)
            with patch("service.pace.calculate", side_effect=ValueError()):
                runner.check(self.folder, v)
                self.assertIsInstance(runner.jobs[self.folder][1].exception(timeout=5), ValueError)
            with self.assertLogs(level="WARNING"):
                runner.check(self.folder, v)
            self.assertFalse(v.view()["pace"]["personal"])
            self.assertEqual(v.pace.failed, v.pace.today)
            self.assertIsNone(v.pace.plan())
