import unittest

from report_size_drill import compare


class ReportSizeTests(unittest.TestCase):
    def test_equal_inventory_and_larger_verified_payload(self):
        result = compare(assignments=3, batch=2, sizes=(2, 16))
        runs = result["runs"]
        self.assertEqual([r["changed_ids"] for r in runs], [2, 16, 16, 2])
        small, large = result["summary"]
        self.assertLess(small["report_bytes"], large["report_bytes"])
        for r in runs:
            for pair in r["trials"]:
                for arm in pair["arms"].values():
                    self.assertEqual(arm["verified"], 3)
                    self.assertEqual(len(arm["page_ns"]), 2)
