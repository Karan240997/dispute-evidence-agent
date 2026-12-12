import os
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from suspension_delta import publish_delta
from suspension_delta_benchmark import fixture
from suspension_stages import fcntl, recover, stage_prefix


@unittest.skipIf(fcntl is None, "local file locking required")
class RecoveryTests(unittest.TestCase):
    def test_lease_outlives_stream_close_at_rename(self):
        with TemporaryDirectory() as folder:
            root = Path(folder)
            before, report = root / "before", root / "report"
            fixture(before, ["x"])
            replace = os.replace

            def check(source, target):
                self.assertEqual(recover(report, "demo", "case-001"), {"active": 1, "reclaimed": 0, "logical_bytes": 0})
                replace(source, target)
            with patch("suspension_delta.os.replace", side_effect=check):
                publish_delta(before, before, "demo", "case-001", report)

    def test_nonregular_and_multiple_links_are_preserved(self):
        with TemporaryDirectory() as folder:
            root = Path(folder)
            report = root / "report"
            report.write_bytes(b"installed")
            prefix = stage_prefix(report, "demo", "c")
            (root / (prefix + "a" * 32)).symlink_to(report)
            (root / (prefix + "b" * 32)).hardlink_to(report)
            (root / (prefix + "c" * 32)).mkdir()
            os.mkfifo(root / (prefix + "d" * 32))
            self.assertEqual(recover(report, "demo", "c"), {"reclaimed": 0, "logical_bytes": 0, "active": 0})
            self.assertEqual(report.read_bytes(), b"installed")
            self.assertEqual(len(list(root.iterdir())), 5)
