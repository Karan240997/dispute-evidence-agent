import unittest

from sweep_profile_drill import measure


class SweepProfileTest(unittest.TestCase):
    def test_partial_page_and_exclusive_stage_accounting(self):
        trial = measure(8, size=5, batch=2)
        for pair in trial["pairs"]:
            arm = pair["arms"]["profile"]
            self.assertEqual(arm["verified"], 5)
            self.assertEqual(len(arm["page_ns"]), 3)
            stages = arm["stages_ms"]
            self.assertEqual(len(stages), 5)
            self.assertTrue(all(value >= 0 for value in stages.values()))
            self.assertLessEqual(sum(stages.values()), arm["total_ns"] / 1e6 + 0.001)
