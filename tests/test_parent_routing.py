from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from parent_routing_drill import routed_report
from parent_contention_drill import SCOPE
from suspension_stages import fcntl, recover, retire_empty, scoped_directory, stage_prefix


@unittest.skipIf(fcntl is None, "requires Linux directory locking")
class RoutedRecoveryTests(unittest.TestCase):
    def test_known_routes_and_scope_isolation_under_shared_bucket(self):
        with TemporaryDirectory() as folder:
            root = Path(folder)
            first, peer = [routed_report(root, i, 4) for i in (0, 1)]
            self.assertEqual(first, root / "parent-2" / "report-0")
            self.assertEqual(peer.parent, first.parent)
            first.parent.mkdir()
            for report in (first, peer):
                stage_dir = scoped_directory(report, *SCOPE, create=True)
                (stage_dir / (stage_prefix(report, *SCOPE) + "a" * 32)).write_bytes(b"test")
            self.assertEqual(recover(first, *SCOPE)["reclaimed"], 1)
            self.assertEqual(retire_empty(first, *SCOPE), "retired")
            self.assertEqual(retire_empty(peer, *SCOPE), "nonempty")
            self.assertEqual(recover(peer, *SCOPE)["reclaimed"], 1)
