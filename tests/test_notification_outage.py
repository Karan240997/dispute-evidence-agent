import json
import os
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory
import unittest
from uuid import uuid4

import psycopg

from correction_inbox import enqueue, initialize_inbox
from inbox_drill import CASE, desk
from inbox_worker import escalate_overdue
from notification_worker import delivery_status


@unittest.skipUnless(os.environ.get('REVIEW_DATABASE_URL'), 'use a disposable PostgreSQL database')
class ReceiverStartupTest(unittest.TestCase):
    def test_missing_receiver_directory_is_deferred_by_cli(self):
        tenant = 'unavailable-' + uuid4().hex
        owner = desk(tenant)
        initialize_inbox(owner.dsn)
        try:
            enqueue(owner, CASE, 'absent', 'child')
            with psycopg.connect(owner.dsn) as conn:
                self.assertEqual(escalate_overdue(owner, CASE, conn, 0, 1), 1)
            with TemporaryDirectory() as tmp:
                path = Path(tmp) / 'missing' / 'db'
                cli = Path(__file__).resolve().parents[1] / 'notification_worker.py'
                result = subprocess.check_output([sys.executable, str(cli), '--case', CASE, '--receiver', str(path)],
                                                 env={**os.environ, 'REVIEW_TENANT': tenant, 'REVIEW_CASES': CASE})
                self.assertEqual(json.loads(result)['deferred'], 1)
            self.assertEqual(delivery_status(owner, CASE)['deferred'], 1)
        finally:
            with psycopg.connect(owner.dsn) as conn:
                conn.execute('DELETE FROM analyst_correction_inbox WHERE tenant_id=%s', (tenant,))
