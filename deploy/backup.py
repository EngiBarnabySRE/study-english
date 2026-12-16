"""Local encrypted service snapshots for the systemd deployment (Linux, Python 3.12)."""
import argparse
from datetime import datetime, timezone
import fcntl
import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import stat
import subprocess
import sys
import tarfile
import tempfile
import time
from zoneinfo import ZoneInfo

UNIT = "study-english.service"
HOME = Path("/opt/study-english")
DATA = Path("/var/lib/study-english")
STORE = Path("/var/backups/study-english")
KEY = Path("/etc/study-english/backup.key")
MARKER = Path("/run/study-english-backup/thaw-required")
NAME = re.compile(r"study-(\d{8}T\d{6}Z)\.tar\.gz\.gpg")
ZONE = ZoneInfo("Europe/Moscow")
CONFIG = [
    Path("/etc/study-english/app.env"), Path("/etc/study-english/token"),
    Path("/etc/nginx/conf.d/study-challenge.conf"), Path("/etc/nginx/conf.d/study-https.conf"),
    *(Path("/etc/systemd/system") / name for name in
      (UNIT, "study-cert.service", "study-cert.timer", "study-backup.service", "study-backup.timer")),
    *(HOME / name for name in ("service", "dist", "deploy", "requirements.txt", "requirements-test.txt")),
]


def require(ok, reason):
    if not ok:
        raise RuntimeError(reason)


def run(*args, timeout=240):
    return subprocess.run(args, timeout=timeout, check=True, stdin=subprocess.DEVNULL,
                          stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True).stdout.strip()


def service_state():
    info = run("systemctl", "show", UNIT, "-p", "InvocationID,FreezerState,ActiveState", timeout=4)
    state = dict(line.split("=", 1) for line in info.splitlines())
    require(state["ActiveState"] == "active" and state["InvocationID"], "Bot is not active")
    return state["InvocationID"], state["FreezerState"]


def thaw():
    if MARKER.is_file():
        run("systemctl", "thaw", UNIT, timeout=6)
        require(service_state()[1] == "running", "Bot was not thawed")
        MARKER.unlink()


def capture(folder):
    dest = folder / DATA.relative_to("/")
    dest.parent.mkdir(parents=True)
    # Fail before pausing the service when this filesystem cannot clone files.
    run("cp", "--reflink=always", DATA / "seed.apkg", folder / "probe", timeout=4)
    (folder / "probe").unlink()
    invocation, status = service_state()
    require(status == "running", "Bot is already frozen")
    start = time.monotonic()
    MARKER.touch(exist_ok=False)
    try:
        run("systemctl", "freeze", UNIT, timeout=4)
        require(service_state() == (invocation, "frozen"), "Could not pause writers")
        # Include all WAL, SHM and journal files in the same snapshot. No slow copy fallback.
        run("cp", "-a", "--reflink=always", "--", DATA, dest, timeout=5)
        require(service_state() == (invocation, "frozen"), "Writers changed during snapshot")
    finally:
        thaw()
    print(f"Bot resumed after {time.monotonic()-start:.3f} s", flush=True)
    require(service_state() == (invocation, "running"), "Unexpected bot restart")
    for path in CONFIG:
        target = folder / path.relative_to("/")
        target.parent.mkdir(parents=True, exist_ok=True)
        run("cp", "-a", "--", path, target)


def manifest(folder):
    hashes = {}
    for path in sorted(folder.rglob("*")):
        require(not path.is_symlink(), "Refusing symbolic link")
        if path.is_dir():
            continue
        require(path.is_file(), "Unexpected file type")
        with path.open("rb") as src:
            hashes[path.relative_to(folder).as_posix()] = hashlib.file_digest(src, "sha256").hexdigest()
    return hashes


def crypt(src, dest, home, decrypt=False):
    mode = ["--decrypt"] if decrypt else ["--cipher-algo", "AES256", "--compress-algo", "none", "--symmetric"]
    run("gpg", "--no-options", "--homedir", home, "--batch", "--no-tty", "--pinentry-mode", "loopback",
        "--no-symkey-cache", "--passphrase-file", KEY, "--output", dest, *mode, src, timeout=600)


def pack(work):
    tree = work / "payload"
    capture(tree)
    index = manifest(tree)
    require("var/lib/study-english/seed.apkg" in index and "etc/study-english/token" in index
            and KEY.relative_to("/").as_posix() not in index, "Invalid scope")
    (tree / "SHA256.json").write_text(json.dumps(index, sort_keys=True), encoding="utf8")
    plain = work / "backup.tar.gz"
    with tarfile.open(plain, "w:gz", compresslevel=3) as out:
        out.dereference = True
        for path in sorted(tree.iterdir()):
            out.add(path, arcname=path.name)
    encrypted = work / "candidate.gpg"
    crypt(plain, encrypted, work / "gnupg")
    plain.unlink()
    return encrypted


def verify(archive, work):
    plain = work / "test.tar.gz"
    crypt(archive, plain, work / "gnupg", decrypt=True)
    restored = work / "restored"
    restored.mkdir()
    with tarfile.open(plain, "r:gz") as src:
        for member in src:
            require(member.isfile() or member.isdir(), "Unexpected archive member")
            src.extract(member, restored, filter="data")
    plain.unlink()
    sums = restored / "SHA256.json"
    expected = json.loads(sums.read_text(encoding="utf8"))
    sums.unlink()
    require(manifest(restored) == expected, "Restored checksums differ")
    require(all((restored / path.relative_to("/")).exists() for path in CONFIG), "Missing config")
    # Validate only the disposable copy. The unprivileged checker never sees the token or key.
    with tempfile.TemporaryDirectory(prefix="study-check-", dir="/var/tmp") as name:
        tmp = Path(name)
        dataset = tmp / "data"
        run("cp", "-a", "--", restored / DATA.relative_to("/"), dataset)
        run("chown", "-R", "studyenglish:studyenglish", tmp)
        out = run("setpriv", "--reuid=studyenglish", "--regid=studyenglish", "--clear-groups",
                  "--no-new-privs", HOME / "venv/bin/python", "-IB", HOME / "deploy/check_snapshot.py",
                  dataset, timeout=600)
    print(f"Restored and verified {len(expected)} files. {out}", flush=True)


def expired(paths):
    # Keep the newest 8 snapshots plus the last snapshot of 14 days and 8 ISO weeks.
    entries = []
    for path in paths:
        match = NAME.fullmatch(path.name)
        if not match or path.is_symlink() or not path.is_file():
            continue
        try:
            stamp = datetime.strptime(match[1], "%Y%m%dT%H%M%SZ").replace(tzinfo=timezone.utc)
        except ValueError:
            continue
        entries.append((stamp.astimezone(ZONE), path))
    days, weeks = set(), set()
    for i, (stamp, path) in enumerate(sorted(entries, reverse=True)):
        day, week = stamp.date(), stamp.isocalendar()[:2]
        keep = i < 8 or (day not in days and len(days) < 14) or (week not in weeks and len(weeks) < 8)
        days.add(day)
        weeks.add(week)
        if not keep:
            yield path


def execute(check):
    require(os.geteuid() == 0, "Run as root")
    for path in (STORE, KEY):
        st = path.lstat()
        require(st.st_uid == 0 and not st.st_mode & 0o077, "Check repository permissions")
    require(stat.S_ISREG(KEY.lstat().st_mode) and KEY.stat().st_size >= 48, "Invalid backup key")
    require(stat.S_ISDIR(STORE.lstat().st_mode), "Invalid repository")
    with (STORE / ".lock").open("a") as lock:
        fcntl.flock(lock.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
        with tempfile.TemporaryDirectory(dir=STORE, prefix=".work-") as name:
            work = Path(name)
            (work / "gnupg").mkdir(mode=0o700)
            if check:
                require(NAME.fullmatch(check), "Specify the backup filename only")
                candidate = STORE / check
                require(not candidate.is_symlink() and candidate.is_file(), "Archive not found")
                verify(candidate, work)
                return
            needed = sum(int(run("du", "-sb", d).split()[0]) for d in (DATA, HOME / "service", HOME / "dist"))
            require(shutil.disk_usage(STORE).free >= 1024**3 + 6*needed, "Insufficient free space")
            target = STORE / datetime.now(timezone.utc).strftime("study-%Y%m%dT%H%M%SZ.tar.gz.gpg")
            candidate = pack(work)
            verify(candidate, work)
            candidate.chmod(0o600)
            with candidate.open("rb") as src:
                os.fsync(src.fileno())
            os.link(candidate, target)
            directory = os.open(STORE, os.O_DIRECTORY | os.O_RDONLY)
            try:
                os.fsync(directory)
            finally:
                os.close(directory)
            require(target == max(p for p in STORE.iterdir() if NAME.fullmatch(p.name)),
                    "Check clock before rotation")
            for old in expired(STORE.iterdir()):
                old.unlink()
            print(f"Published {target.name} ({target.stat().st_size} bytes)")


if __name__ == "__main__":
    os.umask(0o077)
    parser = argparse.ArgumentParser()
    action = parser.add_mutually_exclusive_group()
    action.add_argument("--thaw", action="store_true")
    action.add_argument("--check", metavar="ARCHIVE")
    options = parser.parse_args()
    try:
        if options.thaw:
            thaw()
        else:
            execute(options.check)
    except Exception as err:
        # No credential, profile path or learner content in the service journal.
        if isinstance(err, RuntimeError):
            message = str(err)
        elif isinstance(err, subprocess.CalledProcessError):
            message = f"{Path(err.cmd[0]).name} failed ({err.returncode})"
        else:
            message = type(err).__name__
        print(f"Backup error: {message}", file=sys.stderr)
        sys.exit(1)
