from contextlib import closing
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from suspension_stages import directory_lock, fcntl, recover, recovery_batches, stage_prefix


@unittest.skipIf(fcntl is None, "requires local POSIX locks")
class RecoveryBatchTests(unittest.TestCase):
    def test_all_names_count_and_only_candidates_take_directory_lock(self):
        with TemporaryDirectory() as folder:
            root = Path(folder)
            report = root / "report"
            for i in range(23):
                (root / str(i)).touch()
            name = stage_prefix(report, "t", "c") + "a" * 32
            (root / name).write_bytes(b"abc")
            with patch("suspension_stages.directory_lock", wraps=directory_lock) as locks:
                groups = list(recovery_batches(report, "t", "c", 4))
                self.assertEqual(locks.call_count, 1)
            self.assertEqual(sum(b["examined"] for b in groups), 24)
            self.assertEqual(max(b["examined"] for b in groups), 4)
            self.assertEqual(sum(b["logical_bytes"] for b in groups), 3)
            self.assertEqual(recover(report, "t", "c")["reclaimed"], 0)

    def test_empty_invalid_limit_and_restart_after_early_close(self):
        with TemporaryDirectory() as folder:
            root = Path(folder)
            report = root / "report"
            self.assertEqual(list(recovery_batches(report, "t", "c", 1)), [])
            for size in (0, -1, True):
                with self.assertRaises(ValueError):
                    next(recovery_batches(report, "t", "c", size))
            prefix = stage_prefix(report, "t", "c")
            for i in range(5):
                (root / (prefix + f"{i:032x}")).touch()
            with closing(recovery_batches(report, "t", "c", 1)) as batches:
                first = next(batches)
            self.assertEqual(first["reclaimed"], 1)
            self.assertEqual(recover(report, "t", "c", 1)["reclaimed"], 4)
