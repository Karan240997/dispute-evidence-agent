"""Interrupt delivery between independent commits and recover the original event."""
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
import json
import os
from pathlib import Path
import sqlite3
import subprocess
import sys
from tempfile import TemporaryDirectory
from threading import Barrier
from uuid import uuid4

import psycopg

from correction_inbox import enqueue, initialize_inbox
from inbox_drill import CASE, desk
from inbox_worker import escalate_overdue
from notification_worker import LocalReceiver, deliver_one


class ExitAfterAccept(LocalReceiver):
    def accept(self, *key):
        if not super().accept(*key):
            raise AssertionError('First send should insert a receiver event')
        os._exit(73)


def drill(receiver_path):
    tenant = 'notify-' + uuid4().hex
    peer = tenant + '-peer'
    owner = desk(tenant)
    initialize_inbox(owner.dsn)
    receiver = LocalReceiver(receiver_path)
    rendezvous = Barrier(2)

    def recover(_):
        rendezvous.wait(timeout=10)
        return deliver_one(owner, CASE, receiver)

    def receiver_keys():
        with closing(sqlite3.connect(receiver_path)) as conn:
            return set(conn.execute('SELECT tenant_id, case_id, child_id FROM escalation_events'))

    def acknowledged():
        with psycopg.connect(owner.dsn) as conn:
            return set(conn.execute("""SELECT tenant_id FROM analyst_correction_inbox
                WHERE tenant_id IN (%s,%s) AND notification_acked_at IS NOT NULL""", (tenant, peer)))

    try:
        for account in (tenant, peer):
            target = desk(account)
            assert enqueue(target, CASE, 'missing', 'child')
            with psycopg.connect(owner.dsn) as conn:
                assert escalate_overdue(target, CASE, conn, 0, 1) == 1
        child = subprocess.run([sys.executable, __file__, tenant, str(receiver_path)], timeout=30)
        assert child.returncode == 73
        assert receiver_keys() == {(tenant, CASE, 'child')} and not acknowledged()
        with ThreadPoolExecutor(max_workers=2) as pool:
            outcomes = list(pool.map(recover, range(2)))
        assert outcomes.count('acknowledged_replay') == 1 and outcomes.count(None) == 1
        assert acknowledged() == {(tenant,)}
        assert deliver_one(owner, CASE, receiver) is None
        assert receiver_keys() == {(tenant, CASE, 'child')}
        assert deliver_one(desk(peer), CASE, receiver) == 'delivered'
        assert receiver_keys() == {(tenant, CASE, 'child'), (peer, CASE, 'child')}
        assert acknowledged() == {(tenant,), (peer,)}
        return dict(interrupted_after_receiver_commit=1, acknowledgments_at_crash=0,
                    replacement_workers=2, recovered_acknowledgments=1, duplicate_receiver_events=0,
                    cross_tenant_deliveries=0, same_child_scoped_events=len(receiver_keys()))
    finally:
        with psycopg.connect(owner.dsn) as conn:
            conn.execute('DELETE FROM analyst_correction_inbox WHERE tenant_id IN (%s,%s)', (tenant, peer))


if __name__ == '__main__':
    if not __debug__:
        sys.exit('Run with assertions enabled')
    if len(sys.argv) == 3:
        deliver_one(desk(sys.argv[1]), CASE, ExitAfterAccept(sys.argv[2]))
        sys.exit('No pending event to interrupt')
    with TemporaryDirectory() as folder:
        print(json.dumps(drill(Path(folder) / 'receiver.sqlite'), indent=2))
