import unittest

from validation_phases_drill import experiment


class ValidationPhaseTests(unittest.TestCase):
    def test_stage_agreement_and_rejection_reasons(self):
        run = experiment(3, size=2)
        self.assertEqual(set(run["controls"]), {"pin", "duplicate", "case", "count"})
        self.assertEqual(len(set(reason[1] for reason in run["controls"].values())), 4)
        for pair in run["pairs"]:
            timed = pair["arms"]["staged"]
            self.assertEqual(timed["visits"], 2)
            self.assertLessEqual(sum(timed["stage_ns"].values()), timed["elapsed_ns"])
