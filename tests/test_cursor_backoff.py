import unittest

from cursor_backoff_drill import trial


class CursorBackoffTests(unittest.TestCase):
    def test_other_writer_advance_is_visible_on_retry(self):
        for snapshot in (False, True):
            for finish in (False, True):
                with self.subTest(snapshot=snapshot, finish=finish):
                    run = trial(snapshot, finish)
                    counts = [r["batch"]["examined"] for r in run["retries"]]
                    self.assertEqual(counts, [0] if finish else [1, 2])
                    self.assertEqual(run["verified_outputs"], 5)
