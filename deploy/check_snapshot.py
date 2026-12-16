"""Check an isolated, writable restore. Opening Anki may replay its WAL."""
from contextlib import closing
import os
from pathlib import Path
import sqlite3
import sys
import zipfile


def require(condition):
    if not condition:
        raise ValueError


def check_file(path):
    require(path.is_file())
    if path.suffix == ".apkg":
        with zipfile.ZipFile(path) as package:
            require(package.infolist() and package.testzip() is None)
        return

    # Neither SQLite nor Anki should initialize an absent or empty database.
    with path.open("rb") as stream:
        require(stream.read(16) == b"SQLite format 3\x00")
    if path.suffix == ".anki2":
        from anki.collection import Collection
        with closing(Collection(str(path))) as col:
            require(col.db.list("pragma quick_check") == ["ok"])
            tables = col.db.list("select name from sqlite_master where type='table'")
            require({"notes", "cards", "revlog"}.issubset(tables))
            for table in ("notes", "cards", "revlog"):
                col.db.scalar(f"select count(*) from {table}")
    else:
        with closing(sqlite3.connect(path.as_uri() + "?mode=rw", uri=True)) as db:
            require(db.execute("pragma quick_check").fetchall() == [("ok",)])


def check(root):
    live = Path("/var/lib/study-english").resolve()
    require(root != live and root not in live.parents and live not in root.parents)
    require((root / "profiles").is_dir())
    for name in ("seed.apkg", "feedback.sqlite", "reminders.sqlite"):
        require((root / name).is_file())

    def fail(error):
        raise error

    counts = {".anki2": 0, ".sqlite": 0, ".apkg": 0}
    files = []
    # Finish checking the tree before opening anything that could follow a
    # symlink to a live database, its journal or its media directory.
    for directory, dirs, names in os.walk(root, onerror=fail):
        folder = Path(directory)
        require(not any((folder / name).is_symlink() for name in dirs + names))
        if folder.name == "vocabulary" and folder.parent.parent == root / "profiles":
            require("collection.anki2" in names and "sets.sqlite" in names)
        files.extend(folder / name for name in names if Path(name).suffix in counts)
    for path in files:
        check_file(path)
        counts[path.suffix] += 1
    return "OK " + " ".join(f"{key[1:]}={value}" for key, value in counts.items())


if __name__ == "__main__":
    # Silence native backend diagnostics as well as Python tracebacks. Neither
    # file paths nor exception messages are safe to expose to the journal.
    with os.fdopen(os.dup(1), "w") as report, open(os.devnull, "w") as sink:
        os.dup2(sink.fileno(), 1)
        os.dup2(sink.fileno(), 2)
        try:
            require(len(sys.argv) == 2)
            result = check(Path(sys.argv[1]).resolve(strict=True))
        except Exception as error:
            print("FAIL", type(error).__name__, file=report)
            sys.exit(1)
        print(result, file=report)
