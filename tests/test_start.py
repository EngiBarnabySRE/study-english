"""The first screen must open where telegram.org and other sites are not available."""
from pathlib import Path
import re
import tempfile
import unittest
from unittest.mock import patch

from fastapi.testclient import TestClient

from service.main import Settings, create

ROOT = Path(__file__).resolve().parent.parent


class StartTest(unittest.TestCase):
    def test_page_needs_no_other_site(self):
        page = (ROOT / "index.html").read_text("utf8")
        self.assertEqual(re.findall(r'(?:src|href)="(?:https?:)?//[^"]*', page), [])
        # The bridge comes first, so the app finds the signed launch data.
        self.assertLess(page.index("/telegram-ready.js"), page.index("/src/main.tsx"))

    def test_only_built_files_are_packed_and_kept_by_the_browser(self):
        root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        (root / "dist/assets").mkdir(parents=True)
        (root / "dist/index.html").write_bytes(b"<!doctype html>" + b" " * 2000)
        (root / "dist/assets/index-1a2b.js").write_bytes(b"export const a = 1\n" * 500)
        self.enterContext(patch("service.main.ROOT", root))
        client = self.enterContext(TestClient(create(Settings(root / "data", "", "", frozenset(), demo=True))))
        packed = client.get("/assets/index-1a2b.js", headers={"Accept-Encoding": "gzip"})
        self.assertEqual(packed.headers["content-encoding"], "gzip")
        self.assertEqual(packed.text, "export const a = 1\n" * 500)
        self.assertIn("immutable", packed.headers["cache-control"])
        self.assertNotIn("content-encoding", client.get("/assets/index-1a2b.js",
                                                        headers={"Accept-Encoding": "identity"}).headers)
        for path in ("/", "/api/health", "/assets/missing.js"):
            with self.subTest(path):
                res = client.get(path, headers={"Accept-Encoding": "gzip"})
                self.assertEqual(res.headers["cache-control"], "no-store")
        self.assertNotIn("telegram.org", client.get("/").headers["content-security-policy"])
        self.assertNotIn("content-encoding", client.get("/").headers)


if __name__ == "__main__":
    unittest.main()
