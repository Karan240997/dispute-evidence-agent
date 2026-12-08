"""Page through synthetic suspensions as two operators redrive different children."""
from concurrent.futures import ThreadPoolExecutor
import json
from threading import Barrier
from uuid import uuid4

import psycopg

from correction_inbox import initialize_inbox
from inbox_drill import CASE, desk
from notification_redrive import redrive
from notification_worker import MAX_FAILURES
from suspended_notifications import list_suspended


def seed(conn, tenant, children):
    with conn.cursor() as cur:
        cur.executemany("""INSERT INTO analyst_correction_inbox
            (tenant_id,case_id,child_id,parent_id,trace,escalated_at,notification_failures)
            VALUES (%s,%s,%s,'missing',jsonb_build_object('case_id',%s::text),now(),%s)""",
            [(tenant, CASE, child, CASE, MAX_FAILURES) for child in children])


def drill():
    owner = desk('pages-' + uuid4().hex)
    peer = desk(owner.tenant_id + '-peer')
    initialize_inbox(owner.dsn)
    children = [f'child-{index}' for index in range(8)]
    try:
        with psycopg.connect(owner.dsn) as conn:
            seed(conn, owner.tenant_id, children)
            seed(conn, peer.tenant_id, ['child-4'])
        first = list_suspended(owner, CASE, 3)
        assert first['children'] == children[:3]
        gate = Barrier(3)

        def resume(child):
            gate.wait(timeout=10)
            return redrive(owner, CASE, child, 0, child, 'operator', 'Receiver healthy')

        with ThreadPoolExecutor(max_workers=2) as pool:
            with psycopg.connect(owner.dsn) as held:
                held.execute("""SELECT child_id FROM analyst_correction_inbox
                    WHERE tenant_id=%s AND case_id=%s AND child_id IN ('child-1','child-4')
                    FOR UPDATE""", (owner.tenant_id, CASE)).fetchall()
                operators = [pool.submit(resume, child) for child in ('child-1','child-4')]
                gate.wait(timeout=10)
                # Read while independent redrives cannot yet commit.
                assert list_suspended(owner, CASE, 3, first['next_cursor'])['children'] == children[3:6]
            assert all(task.result(timeout=10) == 'redriven' for task in operators)

        with psycopg.connect(owner.dsn) as conn:
            seed(conn, owner.tenant_id, ['child-00','child-9'])
        second = list_suspended(owner, CASE, 3, first['next_cursor'])
        assert second['children'] == ['child-3','child-5','child-6']
        last = list_suspended(owner, CASE, 3, second['next_cursor'])
        assert last == {'children': ['child-7','child-9'], 'next_cursor': None}
        traversal = first['children'] + second['children'] + last['children']
        fresh = list_suspended(owner, CASE, 100)
        expected = (set(children) - {'child-1','child-4'}) | {'child-00','child-9'}
        assert fresh == {'children': sorted(expected), 'next_cursor': None}
        assert len(traversal) == len(set(traversal)) == 8
        assert list_suspended(peer, CASE, 100)['children'] == ['child-4']
        try:
            list_suspended(peer, CASE, 3, first['next_cursor'])
        except ValueError:
            pass
        else:
            raise AssertionError("Peer accepted a cursor from another assignment")
        return dict(page_sizes=[len(first['children']), len(second['children']), len(last['children'])],
                    unique_children_seen=len(set(traversal)), committed_redrives=len(operators),
                    behind_cursor_seen_on_restart='child-00' in fresh['children'],
                    peer_suspensions=1, cross_tenant_cursor_rejected=True)
    finally:
        with psycopg.connect(owner.dsn) as conn:
            for table in ('analyst_notification_redrives','analyst_correction_inbox'):
                conn.execute(f'DELETE FROM {table} WHERE tenant_id IN (%s,%s)', (owner.tenant_id, peer.tenant_id))


if __name__ == '__main__':
    if not __debug__:
        raise SystemExit("Enable assertions for the drill.")
    print(json.dumps(drill(), indent=2))
