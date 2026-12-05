import json
import os
import unittest
from pathlib import Path

from correction_replay import drill


class CorrectionReplayTest(unittest.TestCase):
    @unittest.skipUnless(os.getenv("REVIEW_DATABASE_URL"), "requires disposable PostgreSQL")
    def test_all_three_correction_orders(self):
        report = drill(os.environ["REVIEW_DATABASE_URL"])
        expected = Path(__file__).resolve().parents[1] / "docs/evidence/correction-replay.json"
        self.assertEqual(report, json.loads(expected.read_text()))
        self.assertEqual(len(report["runs"]), 6)
        self.assertEqual(report["stale_receipts_rejected"], 18)
