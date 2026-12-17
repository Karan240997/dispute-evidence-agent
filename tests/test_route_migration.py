from concurrent.futures import ThreadPoolExecutor
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from route_migration import ReportRoute


class RouteMigrationTests(unittest.TestCase):
    def setUp(self):
        folder = TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name)
        self.route = ReportRoute(self.root, "demo", "case-001", "report-3")
        self.data = {"tenant": "demo", "case": "case-001", "added": [], "removed": [],
                     "added_count": 0, "removed_count": 0, "unchanged_count": 0}
        for version in ("v1", "v2"):
            self.route.path(version).parent.mkdir(parents=True)
        self.route.path("v1").write_text(json.dumps(self.data))

    def test_invalid_candidate_preserves_selected_version(self):
        with self.assertRaises(FileNotFoundError):
            self.route.activate()
        updates = ({"tenant": "peer"}, {"case": "peer"}, {"added_count": 1},
                   {"unchanged_count": True}, {"removed": ["z","a"], "removed_count": 2},
                   {"added": ["x"], "added_count": 1, "removed": ["x"], "removed_count": 1})
        for update in updates:
            with self.subTest(update=update):
                self.route.path("v2").write_text(json.dumps({**self.data, **update}))
                with self.assertRaises(ValueError):
                    self.route.activate()
                self.assertEqual(self.route.selected(), "v1")
                self.assertEqual(self.route.lookup(), self.data)

    def test_racing_activators_and_missing_selected_report(self):
        self.route.path("v2").write_text(json.dumps(self.data))
        with ThreadPoolExecutor(max_workers=4) as pool:
            results = list(pool.map(lambda _: self.route.activate(), range(8)))
        self.assertEqual(results.count("activated"), 1)
        self.assertEqual(results.count("already-active"), 7)
        self.assertEqual(self.route.lookup(), self.data)
        self.route.path("v2").unlink()
        with self.assertRaises(FileNotFoundError):
            self.route.lookup()
        self.assertEqual(self.route.lookup("v1"), self.data)

    def test_explicit_path_and_marker_validation(self):
        self.assertNotEqual(self.route.path("v1"), self.route.path("v2"))
        with self.assertRaises(ValueError):
            self.route.path("v3")
        for name in ("", ".", "..", "../escape", "/report"):
            with self.assertRaises(ValueError):
                ReportRoute(self.root, "demo", "case-001", name)
        self.route.marker.symlink_to(self.root, target_is_directory=True)
        with self.assertRaises(ValueError):
            self.route.lookup()
