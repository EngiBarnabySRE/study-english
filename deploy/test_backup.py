"""Run on Linux from deploy/ with python3 -B -m unittest test_backup."""
from datetime import datetime, timedelta, timezone
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch
import backup


class BackupTests(unittest.TestCase):
    def test_keep_generations_and_ignore_other_files(self):
        with TemporaryDirectory() as tmp:
            base = Path(tmp)
            now = datetime(2026, 1, 3, 18, 15, tzinfo=timezone.utc)
            files = []
            for index in range(4 * 80):
                moment = now - timedelta(hours=6*index)
                p = base / moment.strftime("study-%Y%m%dT%H%M%SZ.tar.gz.gpg")
                p.touch()
                files.append(p)
            for name in ("old.txt", "study-20260101T000000Z.tar.gz", "study-12345678T999999Z.tar.gz.gpg"):
                (base / name).touch()
            (base / "study-19990101T010203Z.tar.gz.gpg").symlink_to("old.txt")
            old = set(backup.expired(base.iterdir()))
            self.assertTrue(old.issubset(files))
            self.assertLessEqual(len(files)-len(old), 30)
            self.assertTrue(old.isdisjoint(files[:8]))
            self.assertTrue(old.isdisjoint(files[:56:4]))
            self.assertIn(files[-1], old)
            self.assertIn(files[9], old)
            # Fourteen daily points can span three ISO weeks. Check the Sunday
            # boundaries directly instead of assuming two whole calendar weeks.
            self.assertEqual(set(files)-old, set(files[:8]) | set(files[:56:4])
                             | {files[24 + 28*i] for i in range(7)})

    def test_never_leave_bot_frozen_after_copy_failure(self):
        with TemporaryDirectory() as tmp:
            marker = Path(tmp) / "marker"
            def simulate(*args, **kwargs):
                if args[:2] == ("cp", "--reflink=always"):
                    args[-1].touch()
                if args[:2] == ("cp", "-a"):
                    raise OSError("copy failed")
            with patch.object(backup, "MARKER", marker), \
                 patch.object(backup, "service_state", side_effect=[
                     ("pid", "running"), ("pid", "frozen"), ("pid", "running")]), \
                 patch.object(backup, "run", side_effect=simulate) as execute:
                with self.assertRaises(OSError):
                    backup.capture(Path(tmp))
                execute.assert_called_with("systemctl", "thaw", backup.UNIT, timeout=6)
                self.assertFalse(marker.exists())

    def test_do_not_thaw_a_previously_frozen_bot(self):
        with TemporaryDirectory() as tmp:
            (Path(tmp)/"probe").touch()
            with patch.object(backup, "service_state", return_value=("pid", "frozen")), \
                 patch.object(backup, "run") as execute:
                with self.assertRaises(RuntimeError):
                    backup.capture(Path(tmp))
                self.assertEqual(execute.call_count, 1)

    def test_hashes_and_unsafe_links(self):
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root/"db").write_bytes(b"before")
            expected = backup.manifest(root)
            (root/"db").write_bytes(b"after")
            self.assertNotEqual(expected, backup.manifest(root))
            (root/"link").symlink_to("db")
            with self.assertRaises(RuntimeError):
                backup.manifest(root)


if __name__ == "__main__":
    unittest.main()
