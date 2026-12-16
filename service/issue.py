"""Print fresh one-use links to an administrator's private SSH terminal."""
from pathlib import Path
import sys

from .invites import Invitations


def main():
    if not sys.stdout.isatty():
        raise SystemExit("Use an interactive terminal.")
    db = Invitations(Path("/var/lib/study-english"))
    try:
        codes = db.issue()
    finally:
        db.close()
    for code in codes:
        print(f"https://t.me/{sys.argv[1]}?start={code}\n")
    if not codes:
        print("Оба профиля уже подключены. Открой бота и отправь /start.")


if __name__ == "__main__":
    main()
