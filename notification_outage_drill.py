"""Exercise per-event notification outages against PostgreSQL and a local receiver."""
from contextlib import closing
import json
from pathlib import Path
import sqlite3
import subprocess
import sys
from tempfile import TemporaryDirectory
from uuid import uuid4

import psycopg

from correction_inbox import enqueue, initialize_inbox
from inbox_drill import CASE, desk
from inbox_worker import escalate_overdue
from notification_worker import LocalReceiver, deliver_one, delivery_status


class OutageReceiver(LocalReceiver):
    def __init__(self, path, affected_tenant):
        super().__init__(path)
        self.affected_tenant = affected_tenant

    def accept(self, tenant_id, case_id, child_id):
        if tenant_id == self.affected_tenant and child_id == 'blocked':
            raise OSError('Synthetic receiver outage')
        return super().accept(tenant_id, case_id, child_id)


def drill(path):
    tenant = 'outage-' + uuid4().hex
    owner = desk(tenant)
    peer = desk(tenant + '-peer')
    initialize_inbox(owner.dsn)
    receiver = OutageReceiver(path, tenant)
    key = (tenant, CASE, 'blocked')

    def restarted_send():
        return subprocess.check_output([sys.executable, __file__, tenant, str(path)],
                                       text=True, timeout=30).strip()

    try:
        for assignee, children in [(owner, ['blocked', 'healthy-1', 'healthy-2']), (peer, ['blocked'])]:
            for child in children:
                assert enqueue(assignee, CASE, 'missing', child)
            with psycopg.connect(owner.dsn) as conn:
                assert escalate_overdue(assignee, CASE, conn, 0, 10) == len(children)

        delays = []
        for attempt, delay in enumerate([30, 60], start=1):
            with psycopg.connect(owner.dsn, autocommit=True) as conn:
                before = conn.execute('SELECT clock_timestamp()').fetchone()[0]
                assert restarted_send() == 'deferred'
                failures, due, after = conn.execute("""SELECT notification_failures,notification_due_at,
                    clock_timestamp() FROM analyst_correction_inbox
                    WHERE (tenant_id,case_id,child_id)=(%s,%s,%s)""", key).fetchone()
                assert failures == attempt and (due-after).total_seconds() <= delay <= (due-before).total_seconds()
                delays.append(delay)
                if attempt == 1:
                    assert delivery_status(owner, CASE)['ready'] == 2
                    for _ in range(2):
                        assert deliver_one(owner, CASE, receiver) == 'delivered'
                    assert delivery_status(peer, CASE)['ready'] == 1
                    assert deliver_one(peer, CASE, receiver) == 'delivered'
                assert deliver_one(owner, CASE, receiver) is None
                assert delivery_status(owner, CASE)['deferred'] == 1
                conn.execute("""UPDATE analyst_correction_inbox SET notification_due_at=clock_timestamp()
                    WHERE (tenant_id,case_id,child_id)=(%s,%s,%s)""", key)
        assert restarted_send() == 'suspended'
        assert restarted_send() == 'None'
        state = delivery_status(owner, CASE)
        assert state == dict(ready=0, deferred=0, suspended=1, inspect_suspended='blocked')
        with psycopg.connect(owner.dsn) as conn:
            failures, ack, due = conn.execute("""SELECT notification_failures,notification_acked_at,
                notification_due_at FROM analyst_correction_inbox
                WHERE (tenant_id,case_id,child_id)=(%s,%s,%s)""", key).fetchone()
            assert (failures, ack, due) == (3, None, None)
        with closing(sqlite3.connect(path)) as conn:
            events = set(conn.execute('SELECT tenant_id,case_id,child_id FROM escalation_events'))
        assert events == {(tenant, CASE, 'healthy-1'), (tenant, CASE, 'healthy-2'), (peer.tenant_id, CASE, 'blocked')}
        return dict(recorded_failures=failures, retry_delays_seconds=delays, suspended=state['suspended'],
                    healthy_same_case_deliveries=2, independent_tenant_deliveries=1,
                    receiver_events=len(events))
    finally:
        with psycopg.connect(owner.dsn) as conn:
            conn.execute('DELETE FROM analyst_correction_inbox WHERE tenant_id IN (%s,%s)', (tenant, peer.tenant_id))


if __name__ == '__main__':
    if not __debug__:
        sys.exit('Run with assertions enabled')
    if len(sys.argv) == 3:
        tenant, path = sys.argv[1:]
        print(deliver_one(desk(tenant), CASE, OutageReceiver(path, tenant)))
    else:
        with TemporaryDirectory() as folder:
            print(json.dumps(drill(Path(folder) / 'receiver.sqlite'), indent=2))
