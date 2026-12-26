"""Settings and workload belong to one Anki collection. Fitting never runs on the study worker."""
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from dataclasses import dataclass
from datetime import date, datetime, timedelta
import hashlib
import logging
import math
from pathlib import Path
from tempfile import TemporaryDirectory

from anki.collection import Collection

from .workload import recommend


MODES = {"calm": 3, "standard": 5, "intensive": 10}
FIRST, MORE, INTERVAL = 500, 100, 30
REVIEWS = "select count(*), coalesce(max(id),0) from revlog where type=1 and ease between 1 and 4"


def weights(conf):
    return tuple(conf.get("fsrsParams6") or conf.get("fsrsParams5") or conf.get("fsrsWeights") or ())


def signature(conf):
    return hashlib.sha256(repr(weights(conf)).encode()).hexdigest()


def start_ms(conf):
    first = conf.get("ignoreRevlogsBeforeDate")
    return int(datetime.fromisoformat(first).timestamp() * 1000) if first and first > "1970-01-01" else 0


def base_mode(number):
    return next((key for key, n in MODES.items() if n == number), "custom")


@dataclass(frozen=True)
class Fit:
    weights: tuple
    count: int
    through: int
    steps: int
    revision: int
    day: str
    preset: int
    since: int


def calculate(path: Path, request: Fit):
    """Use a coherent, disposable snapshot of just this learner's database."""
    with closing(Collection(str(path))) as col:
        if tuple(col.db.first(REVIEWS + " and id>=?", request.since)) != (request.count, request.through):
            return "stale", ()
        backend = col._backend
        args = dict(search="", ignore_revlogs_before_ms=request.since)
        result = backend.compute_fsrs_params(
            **args, current_params=request.weights, num_of_relearning_steps=request.steps,
            health_check=True)
        values = tuple(result.params)
        if (not result.health_check_passed or len(values) != 21 or
                not all(map(math.isfinite, values)) or values == request.weights):
            return "kept", ()
        # Compare like for like on the same history. This is a safeguard, not
        # a promise of better recall on future material.
        old = backend.evaluate_params_legacy(**args, params=request.weights)
        new = backend.evaluate_params_legacy(**args, params=values)
        if (not all(math.isfinite(v) for v in (old.log_loss, old.rmse_bins, new.log_loss, new.rmse_bins))
                or new.log_loss >= old.log_loss or new.rmse_bins > old.rmse_bins):
            return "kept", ()
        return "updated", values


class Pace:
    def __init__(self, profile):
        self.profile = profile
        self.col = profile.col
        self.db = profile.library.db
        self.busy = False
        self._progress = None
        self.db.execute("""create table if not exists pace_settings(
            id integer primary key check(id=1), mode text not null, auto integer not null,
            revision integer not null, checked text, measured integer not null,
            outcome text, failed text, signature text not null)""")
        self.load()

    def config(self):
        return self.col.decks.config_dict_for_deck_id(self.col.decks.selected())

    def load(self):
        row = self.db.execute("""select mode, auto, revision, checked, measured,
                                 outcome, failed, signature from pace_settings where id=1""").fetchone()
        if row and row[-1] == signature(self.config()):
            self.mode, enabled, self.revision, self.last, self.measured, self.outcome, self.failed, _ = row
            self.auto = bool(enabled)
        else:
            self.mode = base_mode(self.config()["new"]["perDay"])
            # A previously tuned or imported preset stays manual until its owner opts in.
            self.auto = not any(weights(conf) for conf in self.col.decks.all_config())
            self.revision, self.measured = 0, 0
            self.last = self.outcome = self.failed = None

    def save(self):
        with self.db:
            self.db.execute("""insert or replace into pace_settings
                (id,mode,auto,revision,checked,measured,outcome,failed,signature) values(1,?,?,?,?,?,?,?,?)""",
                (self.mode, self.auto, self.revision, self.last, self.measured, self.outcome, self.failed,
                 signature(self.config())))

    def set(self, mode, number, auto):
        if (type(auto) is not bool or type(number) is not int or not 0 <= number <= 100
                or (mode != "custom" and MODES.get(mode) != number)):
            raise ValueError("Проверь темп и лимит новых карточек.")
        if number != self.config()["new"]["perDay"]:
            for did in {self.profile.library.home, self.col.decks.selected()}:
                conf = self.col.decks.config_dict_for_deck_id(did)
                if conf["new"]["perDay"] == number:
                    continue
                conf["new"]["perDay"] = number
                self.col.decks.update_config(conf)
        if self.auto != auto:
            self.revision += 1
            self.busy = False
        self.mode, self.auto = mode, auto
        self.save()
        self.profile.library.chose("pace")

    @property
    def today(self):
        return date.fromtimestamp(self.col.sched.day_cutoff - 86400).isoformat()

    def ready_day(self):
        if self.last:
            return (date.fromisoformat(self.last) + timedelta(days=INTERVAL)).isoformat()
        return self.today

    @property
    def threshold(self):
        return MORE if self.last else FIRST

    def plan(self):
        if not self.auto or self.failed == self.today or self.today < self.ready_day():
            return None
        conf = self.config()
        since = start_ms(conf)
        count, latest = self.col.db.first(REVIEWS + " and id>=?", since)
        self._progress = count
        if count < self.measured + self.threshold:
            return None
        return Fit(weights(conf), count, latest, len(conf["lapse"]["delays"]),
                   self.revision, self.today, conf["id"], since)

    def describe(self, daily):
        conf = self.config()
        retention = round(100 * conf["desiredRetention"])
        advice = recommend(self.col, daily, retention)
        count, self._progress = self._progress, None
        if self.auto and count is None:
            count = self.col.db.scalar(REVIEWS + " and id>=?", start_ms(conf))
        progress = max(0, (count or 0) - self.measured)
        if not self.auto:
            status = "Автоподбор выключен. Интервалы по-прежнему зависят от твоих ответов."
        elif self.failed == self.today:
            status = "Проверка не удалась. Параметры сохранены, повторим завтра."
        elif self.busy:
            status = "Проверяем параметры. Можно продолжать занятия."
        elif self.last:
            status = ("Параметры обновлены." if self.outcome == "updated" else
                      "По результатам проверки оставили прежние параметры.")
            status += f" Для следующей нужно ещё {MORE} повторений после проверки и перерыв в {INTERVAL} дней."
        elif progress < FIRST:
            status = f"Первый подбор после {FIRST} повторений. Шаги разучивания не считаются."
        else:
            status = "Данных достаточно. Проверка начнётся при открытии плана или карточек."
        mode = self.mode if MODES.get(self.mode, daily) == daily else "custom"
        return dict(**advice, mode=mode, auto=self.auto, personal=bool(weights(conf)),
                    retention=retention, status=status, last=self.last,
                    progress=min(self.threshold, progress), threshold=self.threshold if self.auto else 0)

    def finish(self, job, outcome, params):
        self.busy = False
        conf = self.config()
        if (not self.auto or job.revision != self.revision or job.weights != weights(conf)
                or job.preset != conf["id"] or job.since != start_ms(conf)
                or job.steps != len(conf["lapse"]["delays"]) or outcome == "stale"):
            return
        if outcome == "error":
            self.failed = self.today
            self.save()
            return
        if self.col.db.scalar(REVIEWS + " and id between ? and ?", job.since, job.through) != job.count:
            return
        if outcome == "updated":
            # The main deck and its filter share a preset. Never alter retention,
            # daily limits, learning steps, existing memory or due dates.
            conf["fsrsParams6"] = list(params)
            self.col.decks.update_config(conf)
            self.profile._change()
        self.last, self.measured, self.outcome = self.today, job.count, outcome
        self.failed = None
        self.save()


class Personalizer:
    """The serial profile worker owns the queue. A separate worker only sees copies."""
    def __init__(self):
        self.jobs = {}
        self.pool = ThreadPoolExecutor(max_workers=1, thread_name_prefix="anki-fit")

    def check(self, folder, profile):
        pace = profile.pace
        entry = self.jobs.get(folder)
        if entry:
            job, future = entry
            if not pace.auto or pace.revision != job.revision:
                self.jobs.pop(folder)
                future.cancel()
                pace.busy = False
                return
            # Do not invalidate the current answer or its undo by installing
            # fitted weights mid-session. Pick up the result at the next opening.
            if not future.done() or (profile.can_undo and profile.undo_day == pace.today):
                pace.busy = True
                return
            self.jobs.pop(folder)
            try:
                outcome, values = future.result()
            except Exception as exc:
                logging.warning("FSRS fit failed (%s)", type(exc).__name__)
                outcome, values = "error", ()
            try:
                pace.finish(job, outcome, values)
            except Exception as exc:
                logging.warning("Could not save FSRS fit (%s)", type(exc).__name__)
                pace.failed = pace.today
            return
        if profile.can_undo and profile.undo_day == pace.today:
            return
        job = pace.plan()
        if job:
            if len(self.jobs) >= 32:
                # Bound queued work and memory even if many learners never return.
                done = next((k for k, (_, f) in self.jobs.items() if f.done()), None)
                if done is None:
                    return
                self.jobs.pop(done)
            # Anki opens SQLite with locking_mode=exclusive. Only its own
            # connection can take the consistent snapshot while a deck is open.
            tmp = TemporaryDirectory(prefix="study-fsrs-")
            try:
                snapshot = Path(tmp.name) / "collection.anki2"
                profile.col.db.execute("vacuum into ?", str(snapshot))
                future = self.pool.submit(calculate, snapshot, job)
            except Exception as exc:
                tmp.cleanup()
                logging.warning("Could not start FSRS fit (%s)", type(exc).__name__)
                pace.failed = pace.today
                return
            future.add_done_callback(lambda _: tmp.cleanup())
            self.jobs[folder] = job, future
            pace.busy = True

    def close(self):
        self.pool.shutdown(wait=True, cancel_futures=True)
        self.jobs.clear()
