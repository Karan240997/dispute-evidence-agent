import os
import unittest
from uuid import uuid4

import psycopg

from correction_inbox import enqueue, initialize_inbox
from handoff import RevisionConflict
from inbox_drill import CASE, desk
from notification_redrive import inspect_notification, redrive


@unittest.skipUnless(os.environ.get('REVIEW_DATABASE_URL'), 'use a disposable PostgreSQL database')
class RedriveTest(unittest.TestCase):
    def test_prior_request_cannot_release_a_later_suspension(self):
        tenant = 'generation-' + uuid4().hex
        assignee = desk(tenant)
        key = (assignee, CASE, 'child')
        initialize_inbox(assignee.dsn)
        try:
            enqueue(assignee, CASE, 'parent', 'child')
            for generation in range(2):
                with psycopg.connect(assignee.dsn) as conn:
                    conn.execute("""UPDATE analyst_correction_inbox
                        SET notification_failures=3, escalated_at=coalesce(escalated_at,now())
                        WHERE (tenant_id,case_id,child_id)=(%s,%s,'child')""", (tenant, CASE))
                if generation:
                    self.assertEqual(redrive(*key, 0, 'first', 'operator', 'fixed'), 'replayed')
                    with self.assertRaises(RevisionConflict):
                        redrive(*key, 0, 'other', 'operator', 'fixed')
                    with self.assertRaises(RevisionConflict):
                        redrive(*key, 0, 'first', 'operator', 'changed')
                    self.assertEqual(inspect_notification(*key)['notification_failures'], 3)
                request = 'first' if generation == 0 else 'second'
                self.assertEqual(redrive(*key, generation, request, 'operator', 'fixed'), 'redriven')
            state = inspect_notification(*key)
            self.assertEqual([r['prior_failures'] for r in state['redrives']], [3, 3])
            self.assertEqual(state['generation'], 2)
        finally:
            with psycopg.connect(assignee.dsn) as conn:
                conn.execute('DELETE FROM analyst_notification_redrives WHERE tenant_id=%s', (tenant,))
                conn.execute('DELETE FROM analyst_correction_inbox WHERE tenant_id=%s', (tenant,))
