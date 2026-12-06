import json
import os
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from inbox_drill import CASE, desk
from notification_drill import drill
from notification_worker import LocalReceiver, deliver_one


class NotificationTest(unittest.TestCase):
    def test_receiver_identity_includes_case(self):
        with TemporaryDirectory() as folder:
            receiver = LocalReceiver(Path(folder) / 'receiver.sqlite')
            self.assertTrue(receiver.accept('A', 'first', 'revision'))
            self.assertTrue(receiver.accept('A', 'second', 'revision'))
            self.assertFalse(receiver.accept('A', 'first', 'revision'))

    @unittest.skipUnless(os.environ.get('REVIEW_DATABASE_URL'), 'use a disposable PostgreSQL database')
    def test_restart_and_tenant_isolation(self):
        with TemporaryDirectory() as folder:
            path = Path(folder) / 'receiver.sqlite'
            expected = Path(__file__).resolve().parents[1] / 'docs/evidence/notification-replay.json'
            self.assertEqual(drill(path), json.loads(expected.read_text()))
            with self.assertRaises(PermissionError):
                deliver_one(desk('isolated'), CASE + '-unassigned', LocalReceiver(path))
