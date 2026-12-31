import unittest
from deferred_cursor_drill import trial


class DeferredCrashTest(unittest.TestCase):
    def test_replayed_retirements_depend_on_commit_boundary(self):
        for snapshot in (False, True):
            for phase, repeated in (("before", 2), ("after", 0)):
                with self.subTest(snapshot=snapshot, phase=phase):
                    result = trial(snapshot, phase)
                    self.assertEqual(result["repeated_absent"], repeated)
                    self.assertEqual(result["verified"], 12)
