"""Race operator requests and replacement workers against one synthetic suspension."""
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
import json
from pathlib import Path
import sqlite3
from tempfile import TemporaryDirectory
from threading import Barrier
from uuid import uuid4

import psycopg

from correction_inbox import enqueue, initialize_inbox
from inbox_drill import CASE, desk
from inbox_worker import escalate_overdue
from notification_redrive import inspect_notification, redrive
from notification_worker import LocalReceiver, deliver_one


def race(action):
    gate = Barrier(2)

    def attempt():
        gate.wait(timeout=10)
        return action()

    with ThreadPoolExecutor(max_workers=2) as workers:
        futures = [workers.submit(attempt) for _ in range(2)]
        return [future.result() for future in futures]


def drill(path):
    tenant = 'redrive-' + uuid4().hex
    owner, peer = desk(tenant), desk(tenant + '-peer')
    key = (owner, CASE, 'child')
    request = (0, 'request-one', 'demo-operator', 'receiver recovered')
    receiver = LocalReceiver(path)
    initialize_inbox(owner.dsn)
    try:
        for assignee in (owner, peer):
            assert enqueue(assignee, CASE, 'missing', 'child')
            with psycopg.connect(owner.dsn) as conn:
                assert escalate_overdue(assignee, CASE, conn, 0, 1) == 1
                conn.execute("""UPDATE analyst_correction_inbox SET notification_failures=3
                    WHERE (tenant_id,case_id,child_id)=(%s,%s,'child')""", (assignee.tenant_id, CASE))
        previous = inspect_notification(*key)
        assert sorted(race(lambda: redrive(*key, *request))) == ['redriven', 'replayed']
        assert sorted(str(x) for x in race(lambda: deliver_one(owner, CASE, receiver))) == ['None', 'delivered']
        after = inspect_notification(*key)
        assert redrive(*key, *request) == 'replayed'
        assert after == inspect_notification(*key)
        receipt, = after['redrives']
        assert tuple(receipt[k] for k in ('generation','request_id','actor','reason')) == request
        assert receipt['recorded_at'] and receipt['prior_failures'] == 3
        assert after['notification_acked_at'] and previous['escalated_at'] == after['escalated_at']
        peer_state = inspect_notification(peer, CASE, 'child')
        assert peer_state['notification_failures'] == 3 and peer_state['redrives'] == []
        assert peer_state['notification_acked_at'] is None
        try:
            redrive(owner, 'unassigned', 'child', *request)
        except PermissionError:
            pass
        else:
            raise AssertionError('Unassigned case permitted')
        with closing(sqlite3.connect(path)) as conn:
            assert conn.execute('SELECT * FROM escalation_events').fetchall() == [(tenant, CASE, 'child')]
        return dict(concurrent_operator_requests=2, audit_receipts=1, preserved_failures=3,
                    replacement_workers=2, receiver_events=1, acknowledgments=1,
                    peer_redrives=0, unauthorized_cases_denied=1)
    finally:
        with psycopg.connect(owner.dsn) as conn:
            conn.execute('DELETE FROM analyst_notification_redrives WHERE tenant_id IN (%s,%s)', (tenant, peer.tenant_id))
            conn.execute('DELETE FROM analyst_correction_inbox WHERE tenant_id IN (%s,%s)', (tenant, peer.tenant_id))


if __name__ == '__main__':
    if not __debug__:
        raise SystemExit("Enable assertions before running this drill.")
    with TemporaryDirectory() as folder:
        print(json.dumps(drill(Path(folder) / 'receiver.sqlite'), indent=2))
