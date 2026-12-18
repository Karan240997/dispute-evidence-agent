from dataclasses import replace
from pathlib import Path
import sqlite3
from tempfile import TemporaryDirectory
import unittest

from late_review import acknowledge, archive_copy, preview
from late_review_drill import fixture
from route_migration import ReportRoute


class LateReviewTests(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.route = fixture(self.root, "case-1", 3)
        self.pair = preview(self.route)

    def test_archive_requires_matching_decision_and_analyst(self):
        with self.assertRaises(ValueError):
            archive_copy(self.route, self.pair, "one")
        acknowledge(self.route, self.pair, "one", "retain")
        for name, action in [("one", "archive-copy"), ("two", "retain")]:
            with self.assertRaises(ValueError):
                acknowledge(self.route, self.pair, name, action)
        with self.assertRaises(ValueError):
            archive_copy(self.route, self.pair, "one")

    def test_exact_bytes_and_replay_after_reopen(self):
        acknowledge(self.route, self.pair, "one", "archive-copy")
        with self.assertRaises(ValueError):
            archive_copy(self.route, self.pair, "two")
        for version in ("v1", "v2"):
            path = self.route.path(version)
            original = path.read_bytes()
            path.write_bytes(original + b" ")
            with self.assertRaises(ValueError):
                archive_copy(self.route, self.pair, "one")
            path.write_bytes(original)
        reopened = ReportRoute(self.root, "demo", "case-1", "report")
        self.assertEqual(archive_copy(reopened, self.pair, "one"), "archived")
        self.assertEqual(archive_copy(reopened, self.pair, "one"), "already-archived")
        with sqlite3.connect(self.root / ".late-reviews.sqlite3") as db:
            self.assertEqual(db.execute("select archived from reviews").fetchall(),
                             [(self.route.path("v1").read_bytes(),)])

    def test_scope_and_selector_validation(self):
        with self.assertRaises(ValueError):
            acknowledge(self.route, replace(self.pair, late="0"*64), "one", "retain")
        self.route.path("v1").write_bytes(self.route.path("v1").read_bytes().replace(b"case-1", b"case-2"))
        with self.assertRaises(ValueError):
            preview(self.route)
        self.route.marker.rmdir()
        with self.assertRaises(ValueError):
            preview(self.route)
