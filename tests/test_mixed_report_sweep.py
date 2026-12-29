import unittest

from mixed_report_sweep import experiment


class MixedSweepTests(unittest.TestCase):
    def test_same_reports_in_different_page_orders(self):
        data = experiment(size=4, batch=2)
        mixed, grouped = data["layouts"].values()
        self.assertNotEqual(mixed["pin"], grouped["pin"])
        self.assertEqual(mixed["large_per_page"], [1, 1])
        self.assertEqual(grouped["large_per_page"], [0, 2])
        for layout in (mixed, grouped):
            self.assertEqual(len(layout["trials"]), 4)
            for trial in layout["trials"]:
                self.assertEqual(trial["examined"], [2, 4])
                for arm in trial["arms"].values():
                    self.assertEqual(arm["verified"], 4)
                    self.assertEqual(arm["max_page_ns"], max(arm["page_ns"]))
