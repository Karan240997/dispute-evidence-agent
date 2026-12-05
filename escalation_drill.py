"""Race two bounded escalation sweeps, recover a late parent, and inspect the durable receipt."""
import json
import sys
from concurrent.futures import ThreadPoolExecutor
from threading import Barrier
from uuid import uuid4

import psycopg
from psycopg import sql

from correction_inbox import apply_ready, enqueue, initialize_inbox
from inbox_drill import CASE, desk
from inbox_worker import escalate_overdue, waiting_report


def drill():
    tenant = 'escalation-' + uuid4().hex
    peer = tenant + '-peer'
    owner = desk(tenant)
    initialize_inbox(owner.dsn)
    rendezvous = Barrier(2)

    def sweep(_):
        with psycopg.connect(owner.dsn, autocommit=True) as conn:
            rendezvous.wait(timeout=10)
            return escalate_overdue(owner, CASE, conn, 3600, 1)

    scope = (tenant, CASE)
    try:
        for who in (tenant, peer):
            for child in ('old', 'legacy', 'fresh'):
                assert enqueue(desk(who, 17), CASE, 'root', child)
        with psycopg.connect(owner.dsn) as conn:
            conn.execute("""UPDATE analyst_correction_inbox SET received_at =
                CASE WHEN child_id='legacy' THEN NULL ELSE CURRENT_TIMESTAMP - interval '2 hours' END
                WHERE tenant_id IN (%s,%s) AND child_id IN ('old','legacy')""", (tenant, peer))
        with ThreadPoolExecutor(max_workers=2) as pool:
            created = sorted(pool.map(sweep, range(2)))
        assert created == [0, 1], created
        with psycopg.connect(owner.dsn, autocommit=True) as conn:
            report = waiting_report(owner, CASE, conn, 3600)
            assert (report['age_unknown'], report['overdue'], report['escalated_open']) == (1, 1, 1)
            assert waiting_report(desk(peer), CASE, conn, 3600)['escalated_open'] == 0
            assert escalate_overdue(owner, CASE, conn, 3600, 10) == 0
            read = """SELECT state, escalated_at FROM analyst_correction_inbox
                      WHERE tenant_id=%s AND case_id=%s AND child_id='old'"""
            state, stamp = conn.execute(read, scope).fetchone()
            assert state == 'waiting' and stamp is not None
            owner.propose(CASE, 'root')
            assert apply_ready(owner, CASE, conn) == {'revision': 'old', 'state': 'applied'}
            assert conn.execute(read, scope).fetchone() == ('applied', stamp)
            assert waiting_report(owner, CASE, conn, 3600)['escalated_open'] == 0
        return dict(competing_sweeps=2, escalation_receipts=1, repeat_marks=0,
                    unknown_age_marks=0, fresh_marks=0, other_tenant_marks=0,
                    successors_after_parent=1, preserved_receipts=1)
    finally:
        with psycopg.connect(owner.dsn) as conn:
            for table in ('analyst_correction_inbox', 'analyst_review_acks',
                          'analyst_review_revisions', 'analyst_review_proposals'):
                conn.execute(sql.SQL('DELETE FROM {} WHERE tenant_id IN (%s,%s)').format(
                    sql.Identifier(table)), (tenant, peer))


if __name__ == '__main__':
    if not __debug__:
        sys.exit('Run the drill with assertions enabled')
    print(json.dumps(drill(), indent=2))
