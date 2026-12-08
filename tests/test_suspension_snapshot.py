import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import Mock, patch

from suspension_snapshot import export_snapshot, snapshot_records


class SnapshotFileTests(unittest.TestCase):
    def test_interrupted_file_is_never_published(self):
        def interrupted(*args):
            yield {'type': 'snapshot'}
            raise RuntimeError("reader interrupted")
        with TemporaryDirectory() as folder:
            path = Path(folder) / 'export.ndjson'
            path.write_text('previous successful export\n')
            with patch('suspension_snapshot.snapshot_records', interrupted), self.assertRaises(RuntimeError):
                export_snapshot(None, 'case', path)
            self.assertEqual(path.read_text(), 'previous successful export\n')
            self.assertEqual(list(path.parent.iterdir()), [path])

    def test_invalid_input_rejected_before_connecting(self):
        desk = Mock()
        with self.assertRaises(ValueError):
            next(snapshot_records(desk, 'case', True))
        desk.authorize.side_effect = PermissionError()
        with self.assertRaises(PermissionError):
            next(snapshot_records(desk, 'unauthorized'))
