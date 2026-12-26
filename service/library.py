"""Per-profile set membership. One Anki card keeps one history across all sets."""
from collections import defaultdict
from dataclasses import dataclass
import html
import json
from pathlib import Path
import re
import sqlite3
import time

from anki.consts import QUEUE_TYPE_NEW, QUEUE_TYPE_SUSPENDED

from . import frequency, starting, variants

CATALOG = json.loads(Path(__file__).with_name("topics.json").read_text("utf8"))
PHRASES = json.loads(Path(__file__).with_name("phrases.json").read_text("utf8"))
LEVELS = json.loads(Path(__file__).with_name("levels.json").read_text("utf8"))
LEVELS.update(json.loads(Path(__file__).with_name("advanced_levels.json").read_text("utf8")))
for key, additions in json.loads(Path(__file__).with_name("context_levels.json").read_text("utf8")).items():
    LEVELS[key].extend(additions)
WORD_LEVEL = {term: key[-2:].upper() for key, terms in LEVELS.items() for term in terms}
VERB_GROUPS = json.loads(Path(__file__).with_name("phrasal.json").read_text("utf8"))
VERBS = json.loads(Path(__file__).with_name("phrasal_cards.json").read_text("utf8"))
VERB_TERMS = frozenset(w for group in VERB_GROUPS for w in group["words"])
for topic in list(CATALOG["topics"]):
    if topic.get("section") == "levels":
        words = LEVELS[topic["key"]]
        topic["words"] = [w for w in words if " " not in w and w not in VERB_TERMS]
        suffix = topic["key"][-2:]
        CATALOG["topics"].append(dict(key="mix_"+suffix, section="levels_all", words=words,
                                      icon=topic["icon"], name=suffix.upper()+" · С выражениями"))
CATALOG["topics"].extend(VERB_GROUPS)
ALL = "all"
KNOWN = "known"
KNOWN_STAMP = "et_known"
PHRASAL = "phrasal_all"
SECTIONS = {ALL: "all", PHRASAL: "phrasal", **{t["key"]: t.get("section", "topics") for t in CATALOG["topics"]},
            **{g["key"]: "phrases" for g in PHRASES}}

# Some original examples teach a combination under a single-word heading.
# Match the actual example so a learner's own use of e.g. "figure" stays in scope.
COMPOUND_EXAMPLES = {
    "The train has already taken off.",
    "The deployment will roll back automatically if health checks fail.",
    "We need to scale out horizontally by adding more nodes.",
    "grep filters out the empty lines from the output.",
    "He gulped down the water after the run.",
    "She had to gulp down her coffee before the meeting.",
    "The toaster won't work; check if it's still plugged in. (см. plug).",
    "Remember to plug in the laptop before it dies.",
    "We had to scale the recipe up to feed forty guests.",
    "I tend to doze off in front of the TV.",
    "He tried to sneak out without waking anyone.",
    "Let me figure out what went wrong.",
    "Don't freak out, we'll fix it.",
    "Zip up your jacket, it's freezing outside.",
    "Zoom in on the corner of the photo.",
}


def verb_notes():
    for item in VERBS:
        title = f'<b>{html.escape(item["phrase"])}</b> /{html.escape(item["ipa"])}/'
        yield dict(word=item["phrase"], front=item["front"],
                   back=(f'{title} — {html.escape(item["translation"])}<br><br>'
                         f'{html.escape(item["example_ru"])}<br><br>{html.escape(item["note"])}'),
                   tags=["engitutor::phrasal::" + item["id"]])


def plain(text):
    return " ".join(html.unescape(re.sub("<[^>]*>", "", re.sub(r"<br\s*/?>", " ", text, flags=re.I))).split())


def normal(s):
    return " ".join(s.casefold().replace("ё", "е").split())


def picture(value):
    return "-".join(format(ord(c), "x") for c in value) if value else None


@dataclass(slots=True)
class Entry:
    id: int
    word: str
    front: str
    short: str
    index: str
    icon: str | None


class Library:
    def __init__(self, folder: Path, col):
        self.col = col
        self.db = sqlite3.connect(folder / "sets.sqlite")
        self.db.executescript("""
            pragma foreign_keys=on;
            create table if not exists selection (id integer primary key, base integer, active text);
            create table if not exists preferences (key text primary key, value integer not null);
            create table if not exists sets (id integer primary key autoincrement, name text not null);
            create table if not exists items (list_id integer references sets(id) on delete cascade,
                                              cid integer not null, primary key(list_id,cid));
            create table if not exists archived_variants(
                cid integer primary key, keep integer not null, prior_did integer, prior_queue integer);
            create table if not exists chosen(name text primary key, at integer not null);
        """)
        starting.init(self.db)
        with self.db:
            self.db.execute("insert or ignore into selection values(1,?,?)", (col.decks.selected(), ALL))
        self.home, self.active = self.db.execute("select base,active from selection").fetchone()
        choice = self.db.execute("select value from preferences where key='study_chosen'").fetchone()
        if choice is None:
            # A profile from before onboarding may already have reviews or a selected set.
            chosen = self.active != ALL or bool(col.db.scalar("select 1 from cards where reps>0 limit 1"))
            with self.db:
                self.db.execute("insert into preferences values('study_chosen',?)", (chosen,))
            self.needs_choice = not chosen
        else:
            self.needs_choice = not choice[0]
        self.deck_name = col.decks.name(self.home)
        col.set_config("applyAllParentLimits", True)
        self.entries = {}
        self.first = {}
        self.revision = 0
        self._install_phrases()
        self.refresh()

    def _install_phrases(self):
        # Stable note tags survive an export, a partial upgrade or a restored set database.
        prefix = "engitutor::dialog::"
        self.dialogs = {}
        for cid, tags in self.col.db.all(
            "select c.id,n.tags from cards c join notes n on n.id=c.nid where n.tags like ?",
            f"%{prefix}%"
        ):
            for tag in tags.split():
                if tag.startswith(prefix):
                    self.dialogs[tag[len(prefix):]] = cid
        model = self.col.models.get(self.col.db.scalar("select mid from notes limit 1"))
        for group in PHRASES:
            for item in group["items"]:
                ident = item["id"]
                if ident in self.dialogs:
                    continue
                note = self.col.new_note(model)
                note.tags = [prefix + ident]
                note["Front"] = item["front"]
                note["Back"] = (f'<b>{html.escape(item["phrase"])}</b> /{html.escape(item["ipa"])}/'
                                f' — {html.escape(item["translation"])}<br><br>{html.escape(item["note"])}')
                self.col.add_note(note, self.home)
                self.dialogs[ident] = self.col.db.scalar("select id from cards where nid=?", note.id)

    def close(self):
        self.db.close()

    def remember_choice(self):
        if self.needs_choice:
            with self.db:
                self.db.execute("update preferences set value=1 where key='study_chosen'")
            self.needs_choice = False

    def chose(self, name, at=None):
        """Remember when the learner made a choice. The Android app may bring an older one later."""
        with self.db:
            self.db.execute("insert or replace into chosen values(?,?)", (name, at or time.time_ns() // 1_000_000))

    def chosen(self, name):
        row = self.db.execute("select at from chosen where name=?", (name,)).fetchone()
        return row[0] if row else 0

    def refresh(self):
        self.revision += 1
        self.entries.clear()
        self.first.clear()
        self.archived = dict(self.db.execute("select cid, keep from archived_variants"))
        self.examples = defaultdict(list)
        self.unique = False
        self.raw = {}
        pack = None
        self._index_entries()
        if frequency.add_missing(self.col, self.home, verb_notes(), self.first, normal):
            self._index_entries()
        # Only opening the profile and adding a note may change positions. Never
        # insert an Anki operation between an answer and the learner's undo.
        if len(self.first) >= frequency.MIN_SEED:
            focus = self.col.decks.id(self.deck_name + "::Подборка", create=False)
            decks = self.home, focus or self.home
            dialogs = set(self.dialogs.values())
            words = {cid: normal(e.word) for cid, e in self.entries.items()}
            pack = frequency.for_profile(self.col, decks, words, dialogs)
            if pack:
                if frequency.refresh_text(self.col, pack["cards"], pack.get("edits", {}), normal):
                    self.entries.clear()
                    self.first.clear()
                    self._index_entries()
                if frequency.add_missing(self.col, self.home, pack["cards"], self.first, normal):
                    self._index_entries()
                    words = {cid: normal(e.word) for cid, e in self.entries.items()}
                if pack.get("variants"):
                    self.unique = True
                    self.archived, revised = variants.consolidate(
                        self.col, self.db, decks, self.raw, pack["variants"], pack.get("edits", {}), words)
                    if revised:
                        self.entries.clear()
                        self.first.clear()
                        self._index_entries()
        self._hide_archived()
        # A suspended card by itself is NOT proof the learner marked it known.
        # Load only the app's own markers, never hidden seed variants.
        marked = {}
        for cid in self.col.db.list("select id from cards where type=0 and queue=-1 and reps=0"):
            if cid in self.entries:
                stamp = json.loads(self.col.get_card(cid).custom_data or "{}").get(KNOWN_STAMP)
                if type(stamp) is int and stamp > 0:
                    marked[cid] = stamp
        self.known = dict(sorted(marked.items(), key=lambda item: item[1]))
        self.archived_seen = len(self.archived.keys() & set(self.col.db.list(
            "select id from cards where queue=-1 and reps>0")))
        del self.raw
        if pack:
            words = {cid: normal(e.word) for cid, e in self.entries.items()}
            frequency.order_new(self.col, decks, words, dialogs, pack["ranks"])
        self.leveled = len(WORD_LEVEL.keys() & self.first.keys())
        self.rebuild()
        self._select(self.active if self.active in self.groups else ALL)

    def _index_entries(self):
        rows = self.col.db.all("select c.id,n.flds from cards c join notes n on n.id=c.nid order by n.id")
        for cid, fields in rows:
            if cid in self.entries:
                continue
            front, back = fields.split("\x1f", 1)
            self.raw[cid] = front
            match = re.search(r"<b>(.+?)</b>", back, re.I)
            term = plain(match[1]) if match else plain(front)
            key = normal(term)
            question = plain(front)
            first = self.first.setdefault(key, cid) == cid
            if not first and self.entries[self.first[key]].front in COMPOUND_EXAMPLES and question not in COMPOUND_EXAMPLES:
                self.first[key] = cid
                first = True
            header = plain(re.split(r"<br\s*/?>", back, maxsplit=1, flags=re.I)[0])
            meaning = header.split("—", 1)[-1].strip()
            photo = picture(CATALOG["icons"].get(key)) if first else None
            self.entries[cid] = Entry(cid, term, question, meaning, normal(header+" "+question), photo)

    def _hide_archived(self):
        for cid, keep in self.archived.items():
            if cid not in self.entries or keep not in self.entries:
                continue
            other = self.entries.pop(cid)
            active = self.entries[keep]
            key = normal(active.word)
            self.first[key] = keep
            active.icon = picture(CATALOG["icons"].get(key))
            active.index += " " + other.index
            if other.front != active.front and other.front not in COMPOUND_EXAMPLES:
                self.examples[keep].append(other)

    def answer_examples(self, cid):
        return "".join("<br><br><b>Другой пример</b><br>" + html.escape(e.front) +
                       "<br>" + html.escape(e.short) for e in self.examples.get(cid, ()))

    def rebuild(self):
        separate = {cid for cid, e in self.entries.items()
                    if normal(e.word) in VERB_TERMS or e.front in COMPOUND_EXAMPLES}
        self.groups = {ALL: ("Основная колода", None, set(self.entries) - separate)}
        verbs = {self.first[w] for w in VERB_TERMS if w in self.first}
        if verbs:
            self.groups[PHRASAL] = ("Все фразовые глаголы", picture("📚"), verbs)
        for topic in CATALOG["topics"]:
            cards = {self.first[t] for t in topic["words"] if t in self.first}
            if cards:
                self.groups[topic["key"]] = (topic["name"], picture(topic["icon"]), cards)
        for group in PHRASES:
            cards = {self.dialogs[item["id"]] for item in group["items"]}
            self.groups[group["key"]] = (group["name"], picture(group["icon"]), cards)
        self.mine = defaultdict(set)
        for sid, name in self.db.execute("select id,name from sets order by id"):
            self.groups[f"p{sid}"] = (name, None, set())
        for sid, cid in self.db.execute("select list_id,cid from items"):
            if cid in self.entries:
                self.groups[f"p{sid}"][2].add(cid)
                self.mine[cid].add(f"p{sid}")

    def _select(self, key):
        if key not in self.groups:
            raise ValueError("Набор не найден.")
        col = self.col
        # Filter only unintroduced cards. Keep all learning, review and relearning cards
        # in scope across changes, leaving due dates, suspended cards and order to Anki.
        name = self.deck_name + "::Подборка"
        focus = col.decks.id(name)
        # Main and named sets share one subdeck and the learner's home preset.
        home_config = col.decks.config_dict_for_deck_id(self.home)
        if col.decks.config_dict_for_deck_id(focus)["id"] != home_config["id"]:
            col.decks.set_config_id_for_deck_dict(col.decks.get(focus), home_config["id"])
        in_focus = set(col.db.list("select id from cards where did=?", focus))
        scope = in_focus | set(col.db.list("select id from cards where did=?", self.home))
        started = set(col.db.list("select id from cards where type<>0 or reps>0")) & scope
        selected = (self.groups[key][2] & scope) | started
        # Use native Anki subdeck scheduling. No copies, suspensions or direct Anki SQL writes.
        def move(ids, destination):
            if fresh := ids - started:
                col.set_deck(list(fresh), destination)
            if existing := ids & started:
                # Anki's set_deck can refit FSRS memory from the log on a deck
                # change, even under the same preset. A topic is only a filter.
                cards = [col.get_card(cid) for cid in existing]
                for card in cards:
                    card.did = destination
                col.update_cards(cards)

        move(in_focus - selected, self.home)
        move(selected - in_focus, focus)
        if col.decks.selected() != focus:
            col.decks.select(focus)
        if key != self.active:
            with self.db:
                self.db.execute("update selection set active=? where id=1", (key,))
            self.active = key
            self.chose("selection")

    def groups_view(self):
        seen = set(self.col.db.list("select id from cards where reps>0"))
        return [{"key": key, "name": name, "icon": icon, "count": len(ids),
                 "section": SECTIONS.get(key, "mine"), "known": len(self.known.keys() & ids),
                 "mine": key.startswith("p") and key[1:].isdigit(), "seen": len(seen & ids)}
                for key, (name, icon, ids) in self.groups.items()]

    def fresh(self):
        """New cards without a single answer, not suspended, buried or in a filtered deck."""
        return set(self.col.db.list("select id from cards where type=0 and queue=0 and reps=0 and odid=0"))

    def by_level(self):
        words = {level: [] for level in starting.LEVELS}
        for cid, entry in self.entries.items():
            if level := WORD_LEVEL.get(normal(entry.word)):
                words[level].append(cid)
        return words

    def set_known(self, card, known):
        self.mark([card.id], time.time_ns() // 1_000_000 if known else None)

    def mark(self, ids, stamp):
        # Save the marker and queue together in ONE Anki operation. Preserve
        # scheduling, other custom fields and membership in every set.
        cards = [self.col.get_card(cid) for cid in ids]
        for card in cards:
            data = json.loads(card.custom_data or "{}")
            if stamp:
                data[KNOWN_STAMP] = stamp
                card.queue = QUEUE_TYPE_SUSPENDED
            else:
                del data[KNOWN_STAMP]
                card.queue = QUEUE_TYPE_NEW
            card.custom_data = json.dumps(data, ensure_ascii=False, separators=(",", ":")) if data else ""
        self.col.update_cards(cards)
        for cid in ids:
            if stamp:
                self.known[cid] = stamp
            else:
                del self.known[cid]

    def search(self, key=ALL, q="", offset=0):
        if key not in ("catalog", KNOWN) and key not in self.groups:
            raise ValueError("Набор не найден.")
        query = normal(q)
        if key == KNOWN:
            items = [self.entries[cid] for cid in reversed(self.known) if query in self.entries[cid].index]
        else:
            ids = self.entries if key == "catalog" else self.groups[key][2]
            items = [e for e in self.entries.values() if e.id in ids and query in e.index]
        if query:
            items.sort(key=lambda e: (normal(e.word)!=query, not normal(e.word).startswith(query),
                                      query not in normal(e.short), len(e.word)))
        return {"active": self.active, "groups": self.groups_view(), "total": len(items),
                "results": [{"id": e.id, "word": e.word, "front": e.front, "meaning": e.short,
                             "icon": e.icon, "mine": sorted(self.mine.get(e.id, set())),
                             "level": WORD_LEVEL.get(normal(e.word)), "known": e.id in self.known}
                            for e in items[offset:offset+30]]}

    def edit(self, action, key, name, cid, enabled):
        name = " ".join(name.split())
        if action in ("create", "rename"):
            if not 1 <= len(name) <= 48 or any(ord(ch)<32 for ch in name):
                raise ValueError("Название должно содержать от 1 до 48 символов.")
            if any(normal(v[0]) == normal(name) for k,v in self.groups.items() if action=="create" or k!=key):
                raise ValueError("Такое название уже занято.")
        if action == "study":
            if key not in self.groups or not self.groups[key][2]:
                raise ValueError("Сначала добавь слова в набор.")
            self._select(key)
            self.remember_choice()
            return key
        if cid is not None and cid not in self.entries:
            raise ValueError("Карточка не найдена.")
        with self.db:
            if action == "create":
                if self.db.execute("select count(*) from sets").fetchone()[0] >= 200:
                    raise ValueError("Создано 200 личных наборов.")
                sid = self.db.execute("insert into sets(name) values(?)", (name,)).lastrowid
                key = f"p{sid}"
                if cid is not None:
                    self.db.execute("insert into items values(?,?)", (sid, cid))
            elif key not in self.groups or not re.fullmatch("p[0-9]+", key):
                raise ValueError("Можно изменять только свои наборы.")
            elif action == "membership" and cid is not None and enabled is not None:
                sql = "insert or ignore into items values(?,?)" if enabled else "delete from items where list_id=? and cid=?"
                self.db.execute(sql, (int(key[1:]), cid))
            elif action == "rename":
                self.db.execute("update sets set name=? where id=?", (name, int(key[1:])))
            elif action == "delete":
                self.db.execute("delete from sets where id=?", (int(key[1:]),))
            else:
                raise ValueError("Неизвестное действие.")
        self.rebuild()
        if key == self.active:
            self._select(key if key in self.groups and self.groups[key][2] else ALL)
        return key
