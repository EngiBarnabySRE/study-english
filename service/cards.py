"""One isolated Anki collection per learner. The caller serializes all Anki operations."""
import html
import re
import secrets
import tempfile
from functools import cached_property
from datetime import date, timedelta
from html.parser import HTMLParser
from pathlib import Path

from anki.collection import (
    CardIdsLimit,
    Collection,
    ExportAnkiPackageOptions,
    ImportAnkiPackageOptions,
    ImportAnkiPackageRequest,
)
from anki.consts import CARD_TYPE_NEW, QUEUE_TYPE_NEW, QUEUE_TYPE_SUSPENDED
from anki.decks import DeckId
from . import starting, voice
from .library import Library, ALL, normal
from .grammar import Grammar
from .dashboard import dashboard, report
from .progress import progress
from .pace import Pace

STARTER = [
    ("The bread is still <b>warm</b>.", "warm", "wɔːrm", "прил. тёплый", "warm milk", "тёплое молоко"),
    ("I usually <b>walk</b> home after class.", "walk", "wɔːk", "гл. ходить пешком", "walk to school", "идти пешком в школу"),
    ("The next bus is already <b>late</b>.", "late", "leɪt", "прил. опаздывающий", "be late for work", "опоздать на работу"),
    ("I put the tickets in my <b>pocket</b>.", "pocket", "ˈpɑːkɪt", "сущ. карман", "a coat pocket", "карман пальто"),
    ("Please <b>close</b> the window before leaving.", "close", "kloʊz", "гл. закрывать", "close the door", "закрыть дверь"),
]


class Conflict(Exception):
    """The displayed question was already answered or is out of date."""


class StorageFull(Exception):
    """Reserve storage for existing learners."""


class CardText(HTMLParser):
    """Keep only the formatting needed for the Basic fields. Never execute a template."""
    allowed = {"b", "i", "em", "strong", "u", "s", "code", "sup", "sub"}

    def __init__(self):
        super().__init__()
        self.text = []
        self.stack = []
        self.skip = 0

    def handle_starttag(self, tag, attrs):
        if tag in ("style", "script"):
            self.skip += 1
        elif not self.skip:
            if tag in self.allowed:
                self.stack.append(tag)
                self.text.append(f"<{tag}>")
            elif tag == "br" or (tag in ("p", "div") and self.text):
                self.text.append("<br>")

    def handle_endtag(self, tag):
        if tag in ("style", "script"):
            self.skip = max(0, self.skip - 1)
        elif not self.skip and self.stack and tag == self.stack[-1]:
            self.text.append(f"</{self.stack.pop()}>")

    def handle_data(self, data):
        if not self.skip:
            self.text.append(html.escape(data, quote=False))


def safe_text(field):
    parser = CardText()
    parser.feed(field)
    parser.close()
    return "".join(parser.text) + "".join(f"</{tag}>" for tag in reversed(parser.stack))


def configure(col, new_limit):
    col.set_config("fsrs", True)
    for config in col.decks.all_config():
        config["new"]["perDay"] = new_limit
        config["rev"]["perDay"] = 9999
        config["desiredRetention"] = 0.9
        col.decks.update_config(config)


def seed_profile(folder: Path, seed: Path | None, limit: int):
    """Create a complete profile before making it visible. Ignore the donor's history."""
    folder.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=folder.parent) as td:
        staging = Path(td) / "init"
        staging.mkdir()
        col = Collection(str(staging / "collection.anki2"))
        try:
            if seed:
                if not seed.is_file():
                    raise ValueError("Missing seed package")
                col.import_anki_package(ImportAnkiPackageRequest(
                    package_path=str(seed),
                    options=ImportAnkiPackageOptions(with_scheduling=False, with_deck_configs=False),
                ))
                ids = col.db.list("select distinct did from cards")
                # An export from this app can contain the active selection too.
                # Only fold that exact child back into its own parent on fresh import.
                if len(ids) == 2:
                    parent, child = sorted(ids, key=lambda did: len(col.decks.name(did)))
                    if col.decks.name(child) == col.decks.name(parent) + "::Подборка":
                        col.set_deck(col.db.list("select id from cards where did=?", child), parent)
                        ids = [parent]
                if len(ids) != 1 or col.db.scalar("select count(*) from revlog"):
                    raise ValueError("Expected a single fresh deck")
                for mid in col.db.list("select distinct mid from notes"):
                    model = col.models.get(mid)
                    if [f["name"] for f in model["flds"]] != ["Front", "Back"] or len(model["tmpls"]) != 1:
                        raise ValueError("Only Basic (Front/Back) decks are supported")
                did = DeckId(ids[0])
            else:
                did = col.decks.id("Daily English")
                model = col.models.current()
                model["tmpls"][0]["qfmt"] = "{{Front}}\n{{tts en_US:Front}}"
                col.models.update_dict(model)
                for sentence, word, ipa, meaning, ex, tr in STARTER:
                    note = col.new_note(model)
                    note["Front"] = sentence
                    note["Back"] = f'<b>{word}</b> /{ipa}/ — {meaning}<br><br><i>"{ex}"</i> — {tr}.'
                    col.add_note(note, did)
            col.decks.select(did)
            configure(col, limit)
        finally:
            col.close()
        staging.rename(folder)


class Vocabulary:
    dashboard = dashboard
    report = report
    progress = progress

    @cached_property
    def drills(self):
        from .drills import Drills
        return Drills(self.library)

    @cached_property
    def dialogues(self):
        from .dialogues import Dialogues
        return Dialogues(self.library.db)

    @cached_property
    def reading(self):
        from .reading import Reading
        return Reading(self)

    @cached_property
    def app_sync(self):
        from .app_sync import Exchange
        return Exchange(self)

    def __init__(self, folder: Path, seed: Path | None = None, limit=5):
        folder = folder.resolve()
        if not folder.exists():
            seed_profile(folder, seed.resolve() if seed else None, limit)
        file = folder / "collection.anki2"
        if not file.is_file():
            raise ValueError("Incomplete profile")
        self.col = Collection(str(file))
        try:
            self.library = Library(folder, self.col)
            self.grammar = Grammar(self.library.db)
            self.pace = Pace(self)
        except Exception:
            self.col.close()
            raise
        self.current = None
        self.can_undo = False
        self.known_undo = None
        self.undo_day = None
        self.view_day = self.col.sched.today
        self.version = secrets.token_hex(16)

    def close(self):
        self.library.close()
        self.col.close()

    def browse(self, key=ALL, query="", offset=0):
        return {**self.library.search(key, query, offset), "version": self.version}

    def detail(self, cid):
        if cid not in self.library.entries:
            raise ValueError("Карточка не найдена.")
        note = self.col.get_card(cid).note()
        return {"id": cid, "front": safe_text(note["Front"]),
                "back": safe_text(note["Back"]) + self.library.answer_examples(cid),
                "icon": self.library.entries[cid].icon, "known": cid in self.library.known,
                **self._sound(cid)}

    def _sound(self, cid):
        """Links to the recorded example and word. A learner's own card may have none."""
        entry = self.library.entries[cid]
        return {"word": entry.word, "audio": voice.find(entry.front), "wordAudio": voice.find(entry.word)}

    @property
    def autoplay(self):
        row = self.library.db.execute("select value from preferences where key='autoplay'").fetchone()
        return bool(row and row[0])

    def set_autoplay(self, enabled):
        with self.library.db as db:
            db.execute("insert or replace into preferences values('autoplay',?)", (int(enabled),))
        return {"autoplay": self.autoplay}

    def edit_set(self, version, action, key=ALL, name="", cid=None, enabled=None):
        self._check(version)
        current = self.library.active
        changed = self.library.edit(action, key, name, cid, enabled)
        if action == "study" or current == changed:
            self._change()
        return {"key": changed, "state": self.view()}

    def _change(self, undo=False, marked=None):
        self.current = None
        self.version = secrets.token_hex(16)
        self.can_undo = undo
        self.known_undo = marked
        self.undo_day = self.pace.today if undo else None

    def _check(self, version):
        if version != self.version:
            raise Conflict

    def _week(self):
        cutoff = self.col.sched.day_cutoff
        last_day = date.fromtimestamp(cutoff) - timedelta(days=1)
        since = (cutoff - 7 * 86400) * 1000
        days = dict(self.col.db.all(
            "select cast((id-?)/86400000 as integer), count(*) from revlog "
            "where id >= ? and ease between 1 and 4 group by 1", since, since
        ))
        return [{"date": (last_day - timedelta(days=6-i)).isoformat(),
                 "reviews": days.get(i, 0)} for i in range(7)]

    def view(self):
        col = self.col
        sched = col.sched
        if self.view_day != sched.today:
            self.view_day = sched.today
            self._change()
        queue = sched.get_queued_cards()
        current = None
        if queue.cards:
            first = queue.cards[0]
            if self.current is None or self.current.id != first.card.id:
                self.version = secrets.token_hex(16)
                self.current = sched.getCard()
            note = self.current.note()
            current = {
                "id": self.current.id,
                "review": bool(self.current.type or self.current.reps),
                "dialog": self.current.id in self.library.dialogs.values(),
                "icon": self.library.entries[self.current.id].icon,
                "mine": sorted(self.library.mine.get(self.current.id, set())),
                "front": safe_text(note["Front"]),
                "back": safe_text(note["Back"]) + self.library.answer_examples(self.current.id),
                "intervals": list(sched.describe_next_states(first.states)),
                **self._sound(self.current.id),
            }
        else:
            self.current = None
        did = col.decks.selected()
        daily = col.decks.config_dict_for_deck_id(did)["new"]["perDay"]
        today_limit = col.decks.get(did).get("newLimitToday") or {}
        return {
            "version": self.version,
            "card": current,
            "sound": voice.ready(),
            "autoplay": self.autoplay,
            "undo": self.can_undo,
            "known_count": len(self.library.known),
            "known_undo": self.known_undo,
            "deck": self.library.groups[self.library.active][0],
            "main_count": len(self.library.groups[ALL][2]),
            "active": self.library.active,
            "needs_choice": self.library.needs_choice,
            "start": starting.chosen(self.library.db),
            "daily": daily,
            "extra_options": self._extra_options() if current is None else [],
            "extra_today": today_limit.get("today") == self.view_day,
            "pace": self.pace.describe(daily),
            "total": len(self.library.entries),
            "headings": len(self.library.first),
            "leveled": self.library.leveled,
            "seen": col.db.scalar("select count(*) from cards where reps>0") - self.library.archived_seen,
            "counts": [queue.new_count, queue.learning_count, queue.review_count],
            "week": self._week(),
        }

    def _study_decks(self):
        # Parent limits are enabled. The same focus subdeck follows the
        # learner across sets, so one allowance is shared for the entire day.
        return [self.col.decks.get(did) for did in (self.library.home, self.col.decks.selected())]

    def _used_today(self, deck, field):
        day, n = deck[field]
        return n if day == self.view_day else 0

    def _extra_options(self):
        if self.library.needs_choice:
            return []
        col = self.col
        did = col.decks.selected()
        tree = col.sched.deck_due_tree(did)
        if tree.review_uncapped or not tree.new_uncapped:
            return []
        remaining = tree.new_uncapped
        if not col.decks.get_deck_configs_for_update(did).new_cards_ignore_review_limit:
            # New cards also consume review capacity on these presets. Never
            # increase that cap or unlock overdue reviews as a side effect.
            for deck in self._study_decks():
                override = deck.get("reviewLimitToday") or {}
                cap = deck.get("reviewLimit")
                if override.get("today") == self.view_day:
                    cap = override["limit"]
                if cap is None:
                    cap = col.decks.config_dict_for_deck_id(deck["id"])["rev"]["perDay"]
                left = cap - self._used_today(deck, "revToday") - self._used_today(deck, "newToday")
                remaining = min(remaining, left)
        return sorted({min(remaining, n) for n in (5, 10, 20)}) if remaining > 0 else []

    def extra(self, version, amount):
        self._check(version)
        sched = self.col.sched
        if (self.view_day != sched.today or self.current or sched.get_queued_cards().cards
                or type(amount) is not int or amount not in self._extra_options()):
            raise Conflict
        # Use Anki's "today only" override. Base it on cards actually started,
        # even if the learner changed the usual pace after finishing a batch.
        for deck in self._study_decks():
            deck["newLimitToday"] = {"today": self.view_day,
                                     "limit": self._used_today(deck, "newToday") + amount}
            self.col.decks.update_dict(deck)
        self._change()
        return self.view()

    def mark_known(self, version):
        self._check(version)
        queue = self.col.sched.get_queued_cards()
        if (self.view_day != self.col.sched.today or not self.current or not queue.cards
                or self.current.id != queue.cards[0].card.id):
            raise Conflict
        card = self.col.get_card(self.current.id)
        if card.type != CARD_TYPE_NEW or card.queue != QUEUE_TYPE_NEW or card.reps or card.odid:
            raise Conflict
        self.library.set_known(card, True)
        self.library.remember_choice()
        self._change(marked={"id": card.id, "word": self.library.entries[card.id].word})
        return self.view()

    def restore_known(self, version, cid):
        self._check(version)
        if type(cid) is not int or cid not in self.library.known:
            raise Conflict
        card = self.col.get_card(cid)
        if card.type != CARD_TYPE_NEW or card.queue != QUEUE_TYPE_SUSPENDED or card.reps or card.odid:
            raise Conflict
        self.library.set_known(card, False)
        self._change()
        return self.view()

    def start_levels(self):
        return starting.describe(self.library)

    def set_start(self, version, level):
        self._check(version)
        starting.choose(self.library, level)
        self._change()
        return self.view()

    def grade(self, version, rating):
        self._check(version)
        queue = self.col.sched.get_queued_cards()
        if not self.current or not queue.cards or self.current.id != queue.cards[0].card.id:
            raise Conflict
        if rating not in (1, 2, 3, 4):
            raise ValueError("Invalid grade")
        self.col.sched.answerCard(self.current, rating)
        self.library.remember_choice()
        self._change(undo=True)
        return self.view()

    def undo(self, version):
        self._check(version)
        if not self.can_undo:
            raise Conflict
        self.col.undo()
        self._change()
        return self.view()

    def limit(self, version, number):
        return self.set_pace(version, "custom", number, self.pace.auto)

    def set_pace(self, version, mode, number, auto):
        self._check(version)
        previous = self.pace.config()["new"]["perDay"]
        self.pace.set(mode, number, auto)
        if previous != number:
            # An explicit change (including pausing new cards) takes effect now.
            for deck in self._study_decks():
                if (deck.get("newLimitToday") or {}).get("today") == self.col.sched.today:
                    deck["newLimitToday"] = None
                    self.col.decks.update_dict(deck)
        self._change()
        return self.view()

    def write(self, sentence, word, answer):
        """A learner's own card. Returns its number. The library learns about the card at the next refresh."""
        if not word or word not in sentence or not answer:
            raise ValueError("Укажи слово точно как в предложении и добавь перевод.")
        if any(ord(c)<32 and c != "\n" for c in sentence+word+answer):
            raise ValueError("Недопустимый символ.")
        # «art» in «a part of art» is the last word, not a piece of the second one.
        whole = re.search(r"(?<!\w)" + re.escape(word) + r"(?!\w)", sentence)
        at = whole.start() if whole else sentence.index(word)
        before, after = sentence[:at], sentence[at + len(word):]
        front = html.escape(before) + "<b>" + html.escape(word) + "</b>" + html.escape(after)
        if self.col.db.scalar("select 1 from notes where sfld=? limit 1", sentence):
            raise ValueError("Это предложение уже есть в колоде.")
        if self.library.unique and normal(word) in self.library.first:
            raise ValueError("Такое слово или выражение уже есть. Найди карточку в поиске и добавь в свой набор.")
        mid = self.col.db.scalar("select mid from notes limit 1")
        note = self.col.new_note(self.col.models.get(mid))
        note["Front"] = front
        note["Back"] = "<b>" + html.escape(word) + "</b> — " + html.escape(answer).replace("\n", "<br>")
        self.col.add_note(note, self.library.home)
        return self.col.db.scalar("select id from cards where nid=?", note.id)

    def add(self, version, sentence, word, answer):
        self._check(version)
        cid = self.write(sentence, word, answer)
        self.library.refresh()
        if self.library.active.startswith("p") and self.library.active[1:].isdigit():
            self.library.edit("membership", self.library.active, "", cid, True)
        self._change()
        return self.view()

    def export(self, include_archive=False):
        with tempfile.TemporaryDirectory() as td:
            dest = Path(td) / "vocabulary.apkg"
            self.col.export_anki_package(out_path=str(dest), options=ExportAnkiPackageOptions(
                with_scheduling=True, with_media=True, with_deck_configs=True, legacy=False
            ), limit=None if include_archive or not self.library.archived else CardIdsLimit(list(self.library.entries)))
            return dest.read_bytes()
