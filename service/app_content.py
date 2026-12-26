"""Everything the Android app needs to work without a network: lessons, tests, texts, dialogues, the list of recordings.

The learner's cards come with the exchange of data, see app_sync. The phone asks for this pack again only when its
mark changes, so new lessons reach the phone without a new version of the app.
"""
from functools import lru_cache
import gzip
from hashlib import sha256
import json
import os
from pathlib import Path
import re
import zlib

from . import authored, catalog, coursebook, dialogues, drill_tasks, reader_pool, starting, voice

FORMAT = 1
MAX_REQUEST = 4_000_000
DOWNLOADS = Path(os.environ.get("APP_DIR", "").strip() or Path(__file__).resolve().parent.parent / "app")


def pack(value):
    return gzip.compress(json.dumps(value, ensure_ascii=False, separators=(",", ":")).encode(), 6, mtime=0)


def unpack(raw):
    """A request of the phone. The limit protects the server from a small file that grows without end."""
    reader = zlib.decompressobj(31)
    data = reader.decompress(raw, MAX_REQUEST)
    if reader.unconsumed_tail or not reader.eof:
        raise ValueError("Too much data")
    return data


def _task(task):
    """A lesson with its own patterns keeps them as text, because the phone compiles them itself."""
    task = dict(task)
    if "accept" in task:
        task["accept"] = task["accept"].pattern
        task["mistakes"] = [[pattern.pattern, why] for pattern, why in task["mistakes"]]
    return task


def _lesson(key):
    book, item = coursebook.material(key), coursebook.PLAN[key]
    return {"guide": book.guide, "theory": coursebook.theory_level(item["level"])[item["code"]],
            "tasks": [_task(t) for t in book.tasks], "tests": [_task(t) for t in book.tests],
            "reviews": [[_task(t) for t in pair] for pair in book.reviews]}


def _articles():
    found = {**catalog.stories(), **catalog.features(), **authored.texts()}
    found |= {key: reader_pool.practice_article(key) for key in reader_pool.practice()}
    for code, book in catalog.editions().items():
        for number in range(1, len(book["pages"]) + 1):
            found[f"book_{code}_{number}"] = catalog.book_part(f"book_{code}_{number}")
    return found


def _meta(item):
    return [item[k] for k in ("title", "level", "topic", "genre", "full", "words")] + [list(item["grammar"])]


def _reading():
    core = reader_pool.core()
    levels = {level: reader_pool.index(level) for level in catalog.LEVELS}
    topics = [key for key in catalog.TOPICS if key != "all"]
    groups = {topic: [key for key, story in catalog.stories().items() if story["topic"] == topic] for topic in topics}
    return {
        "topics": catalog.TOPICS, "levels": catalog.LEVELS, "subjects": reader_pool.SUBJECTS, "genres": reader_pool.GENRES,
        "texts": list(authored.texts()), "features": list(catalog.features()), "practice": list(reader_pool.practice()),
        "stories": list(catalog.stories()), "groups": groups,
        "core": {key: _meta(item) for key, item in core.items()},
        "byLevel": {level: {key: _meta(items[key]) for key in catalog.stories()} for level, items in levels.items()},
        "books": {code: {**{k: book[k] for k in ("key", "level", "topic", "title", "author", "url")}, "total": len(book["pages"])}
                  for code, book in catalog.editions().items()},
    }


def build():
    items = {
        "course": {"plan": list(coursebook.PLAN.values()), "short": coursebook.SHORT},
        "starting": {"levels": starting.LEVELS, "examples": starting.EXAMPLES},
        "translations": drill_tasks.TRANSLATIONS,
        "dialogues": list(dialogues.SCENARIOS.values()),
        "reading": _reading(),
        "voice": {name[:2] + name[3:-4]: value if isinstance(value, list) else [value, None] for name, value in voice.index.items()},
    }
    items |= {"lesson/" + key: _lesson(key) for key in coursebook.PLAN}
    items |= {"article/" + key: article for key, article in _articles().items()}
    return items


@lru_cache(maxsize=1)
def _ready():
    items = build()
    raw = json.dumps(items, ensure_ascii=False, separators=(",", ":"), sort_keys=True).encode()
    name = sha256(raw).hexdigest()[:16]
    return name, pack({"format": FORMAT, "mark": name, "items": items})


def mark():
    return _ready()[0]


def packed():
    return _ready()[1]


# The app itself -------------------------------------------------------------------

FILE = re.compile(r"[A-Za-z0-9][A-Za-z0-9._-]{0,60}\.apk")


def release():
    """What the phone needs to offer an update. The file app.json lies next to the APK."""
    try:
        data = json.loads((DOWNLOADS / "app.json").read_text("utf8"))
        return {"build": int(data["build"]), "version": str(data["version"]), "file": str(data["file"]),
                "notes": str(data.get("notes", ""))} if FILE.fullmatch(str(data["file"])) else None
    except (OSError, ValueError, KeyError, TypeError):
        return None


def download(name):
    path = DOWNLOADS / name
    return path if FILE.fullmatch(name) and path.is_file() else None
