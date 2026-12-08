"""Compare a retained snapshot and a later live view across committed queue changes."""
from contextlib import closing
import json
from pathlib import Path
from tempfile import TemporaryDirectory
from uuid import uuid4

import psycopg

from correction_inbox import initialize_inbox
from inbox_drill import CASE, desk
from notification_redrive import redrive
from suspended_notifications import list_suspended
from suspension_page_drill import seed
from suspension_snapshot import export_snapshot, snapshot_records


def inspect(records, tenant):
    first, *rows, last = records
    assert first['type'] == 'snapshot' and first['tenant'] == tenant and first['case'] == CASE
    assert first['started_at'] and first['snapshot'] and first['version'] == 1
    assert last == {'type': 'complete', 'count': len(rows)}
    assert all(row['type'] == 'suspension' for row in rows)
    return [row['child_id'] for row in rows]


def drill():
    owner = desk('snapshot-' + uuid4().hex)
    peer = desk(owner.tenant_id + '-peer')
    initialize_inbox(owner.dsn)
    original = [f'child-{i}' for i in range(8)]
    try:
        try:
            next(snapshot_records(owner, CASE + '-unassigned'))
        except PermissionError:
            pass
        else:
            raise AssertionError("Unassigned case export succeeded")
        with closing(snapshot_records(owner, CASE)) as empty:
            assert inspect(list(empty), owner.tenant_id) == []
        with psycopg.connect(owner.dsn) as conn:
            seed(conn, owner.tenant_id, original)
            seed(conn, peer.tenant_id, ['child-4', 'peer-only'])
        with closing(snapshot_records(owner, CASE, batch_size=3)) as reader:
            prefix = [next(reader) for _ in range(4)]  # header and first batch
            assert redrive(owner, CASE, 'child-4', 0, 'retry', 'operator', 'Receiver recovered') == 'redriven'
            with psycopg.connect(owner.dsn) as writer:
                seed(writer, owner.tenant_id, ['child-9'])
            retained = inspect(prefix + list(reader), owner.tenant_id)
        assert retained == original
        with TemporaryDirectory() as folder:
            dest = Path(folder) / 'suspensions.ndjson'
            export_snapshot(owner, CASE, dest, batch_size=3)
            fresh = inspect([json.loads(line) for line in dest.read_text().splitlines()], owner.tenant_id)
        expected = sorted(set(original) - {'child-4'} | {'child-9'})
        assert fresh == expected == list_suspended(owner, CASE)['children']
        assert list_suspended(peer, CASE)['children'] == ['child-4','peer-only']
        return dict(initial_count=len(original), retained_count=len(retained), fresh_count=len(fresh),
                    retained_only=sorted(set(retained)-set(fresh)), fresh_only=sorted(set(fresh)-set(retained)),
                    peer_only_id_leaked='peer-only' in retained or 'peer-only' in fresh)
    finally:
        with psycopg.connect(owner.dsn) as conn:
            for table in ('analyst_notification_redrives', 'analyst_correction_inbox'):
                conn.execute(f'DELETE FROM {table} WHERE tenant_id IN (%s,%s)', (owner.tenant_id,peer.tenant_id))


if __name__ == '__main__':
    if not __debug__:
        raise SystemExit("Enable assertions for the drill.")
    print(json.dumps(drill(), indent=2))
