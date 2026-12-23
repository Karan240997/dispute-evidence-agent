import unittest

from full_sweep_drill import experiment, stable_crossover


class FullSweepTests(unittest.TestCase):
    def test_last_crossing_only(self):
        self.assertEqual(stable_crossover([2, 2, 4], [1, 5, 1]), 3)
        self.assertEqual(stable_crossover([2], [2]), 1)
        self.assertIsNone(stable_crossover([2], [3]))
        with self.assertRaises(ValueError):
            stable_crossover([1], [])

    def test_partial_final_page_and_both_orders(self):
        study = experiment(5, (3,))
        for trial in study["trials"]:
            for arm in trial["arms"].values():
                self.assertEqual(len(arm["page_ns"]), 2)
                self.assertEqual(arm["verified"], 5)
