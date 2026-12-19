from dataclasses import replace
from hashlib import sha256
from pathlib import Path
import sqlite3
from tempfile import TemporaryDirectory
import unittest

from archive_restore import restore, verify
from archive_restore_drill import trial
from late_review import acknowledge, archive_copy, preview
from late_review_drill import fixture


class RestoreTests(unittest.TestCase):
    def setUp(self):
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.output = Path(temp.name) / "offline"
        self.route = fixture(Path(temp.name) / "reviews", "case-1", 3)
        self.pair = preview(self.route)
        acknowledge(self.route, self.pair, "analyst", "archive-copy")

    def test_offline_race(self):
        self.assertEqual(trial(7)["replays"], 7)

    def test_missing_copy_and_mismatched_key(self):
        with self.assertRaises(ValueError):
            restore(self.route, self.pair, self.output)
        archive_copy(self.route, self.pair, "analyst")
        for route, pair in [(replace(self.route, case="case-2"), self.pair),
                            (replace(self.route, name="other"), self.pair),
                            (self.route, replace(self.pair, active="other"))]:
            with self.assertRaises(ValueError):
                restore(route, pair, self.output)
        self.assertFalse(self.output.exists())

    def test_corrupt_blob_and_wrong_assignment(self):
        archive_copy(self.route, self.pair, "analyst")
        content = self.route.path("v1").read_bytes().replace(b"case-1", b"case-2")
        with sqlite3.connect(self.route.root / ".late-reviews.sqlite3") as db:
            db.execute("UPDATE reviews SET archived=?", (content,))
        with self.assertRaisesRegex(ValueError, "checksum"):
            restore(self.route, self.pair, self.output)
        with self.assertRaisesRegex(ValueError, "assignment"):
            verify(content, self.route, sha256(content).hexdigest())
        self.assertFalse(self.output.exists())

    def test_existing_conflict_preserved(self):
        archive_copy(self.route, self.pair, "analyst")
        self.output.write_bytes(b"existing")
        with self.assertRaisesRegex(ValueError, "checksum"):
            restore(self.route, self.pair, self.output)
        self.assertEqual(self.output.read_bytes(), b"existing")
