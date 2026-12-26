"""Recorded speech. The files live outside the repository and the learner databases."""
import hashlib
import json
import os
from pathlib import Path
import re

NAME = re.compile(r"[0-9a-f]{2}/[0-9a-f]{14}\.mp3")
folder = None
index = {}


def clean(text):
    """One spelling for every place that shows the same English phrase."""
    text = re.sub(r"\[([^\[\]]+)\]", r"\1", text)
    text = re.sub("[’‘ʼ]", "'", re.sub("[“”«»]", '"', text))
    return " ".join(text.split())


def name(text):
    digest = hashlib.sha256(clean(text).encode()).hexdigest()[:16]
    return f"{digest[:2]}/{digest[2:]}.mp3"


def load(path=None):
    """Read the list of recordings. Without the folder the app works silently."""
    global folder, index
    folder, index = Path(path) if path else None, {}
    if folder and (folder / "index.json").is_file():
        index = json.loads((folder / "index.json").read_text("utf8"))


def ready():
    return bool(index)


def find(text):
    key = name(text)
    if key not in index:
        return None
    # Browsers keep a recording for a year. A new take has a new mark, so nobody hears the old one.
    mark = index[key][1] if isinstance(index[key], list) else None
    return f"/audio/{key}" + (f"?v={mark}" if mark else "")


def bundle(names):
    """Many recordings in one answer for the Android app: name, size and data one after another."""
    parts = []
    for item in dict.fromkeys(names):
        # Only the listed names exist, so a path can't lead anywhere else.
        if item in index and (folder / item).is_file():
            data = (folder / item).read_bytes()
            parts += [item.encode("ascii"), len(data).to_bytes(4, "big"), data]
    return b"".join(parts)


def heard(payload):
    """Recordings for the English phrases of an answer. Options of a task stay silent."""
    found = {}

    def walk(value):
        if isinstance(value, dict):
            for key, item in value.items():
                if key not in ("options", "choices"):
                    walk(item)
        elif isinstance(value, (list, tuple)):
            for item in value:
                walk(item)
        elif isinstance(value, str) and value not in found and re.search("[A-Za-z]", value):
            path = find(value)
            if path:
                found[value] = path

    if index:
        walk(payload)
    return found


# On the server the folder lies beside service and dist, outside the learners' data and their backups.
load(os.environ.get("AUDIO_DIR", "").strip() or Path(__file__).resolve().parent.parent / "audio")
