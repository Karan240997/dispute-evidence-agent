from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from maintenance_cursor import resume
from maintenance_cursor_drill import prepare_counts


class ReportBudgetTests(unittest.TestCase):
    def test_both_readers_resume_at_first_deferred_line(self):
        for snapshot in (False, True):
            with self.subTest(snapshot=snapshot), TemporaryDirectory() as tmp:
                root = Path(tmp)
                source, pin, rows = prepare_counts(root, [8, 8, 2048, 8])
                sizes = [p.stat().st_size for p, _, _ in rows]
                budget = sum(sizes[:2])
                state = root / "state"
                with self.assertRaises(ValueError):
                    resume(source, pin, state, 16, report_byte_budget=0)
                pages = [resume(source, pin, state, 16, snapshot=snapshot, report_byte_budget=budget)
                         for _ in range(4)]
                self.assertEqual([p["admitted_report_bytes"] for p in pages],
                                 [budget, sizes[2], sizes[3], 0])
                self.assertEqual([p["batch"]["retired"] for p in pages], [2, 1, 1, 0])
                self.assertEqual([p["complete"] for p in pages], [False, False, True, True])
