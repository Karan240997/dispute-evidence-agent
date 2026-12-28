import unittest

from paired_report_sweep import experiment


class PairedSweepTests(unittest.TestCase):
    def test_alternates_order_and_finishes_partial_page_in_both_arms(self):
        result = experiment(8, size=3, batch=2, pairs=2)
        first, second = result["trials"]
        self.assertEqual(first["order"], ["reference", "single"])
        self.assertEqual(second["order"], ["single", "reference"])
        for trial in (first, second):
            self.assertEqual([page["examined"] for page in trial["receipts"]], [2, 3])
            self.assertTrue(trial["receipts"][-1]["complete"])
            for arm in trial["arms"].values():
                self.assertEqual(arm["verified"], 3)
                self.assertEqual(sum(arm["page_ns"]), arm["total_ns"])
