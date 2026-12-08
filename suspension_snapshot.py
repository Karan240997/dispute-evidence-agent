"""Retain one assigned case's suspended child IDs at a single database snapshot."""
import argparse
from contextlib import closing
import json
import os
from pathlib import Path
from tempfile import NamedTemporaryFile

import psycopg

from evidence import Store
from handoff import configured
from suspended_notifications import read_children


def snapshot_records(desk, case_id, batch_size=100):
    desk.authorize(case_id)
    if type(batch_size) is not int or not 1 <= batch_size <= 100:
        raise ValueError("Batch size must be between 1 and 100.")
    with psycopg.connect(desk.dsn) as conn:
        conn.execute('SET TRANSACTION ISOLATION LEVEL REPEATABLE READ READ ONLY')
        started, snapshot = conn.execute(
            "SELECT transaction_timestamp(), pg_current_snapshot()::text").fetchone()
        yield {'type': 'snapshot', 'version': 1, 'tenant': desk.tenant_id, 'case': case_id,
               'started_at': started.isoformat(), 'snapshot': snapshot}
        after = ''
        count = 0
        while True:
            children = read_children(conn, desk.tenant_id, case_id, after, batch_size)
            for child in children:
                yield {'type': 'suspension', 'child_id': child}
            count += len(children)
            if len(children) < batch_size:
                break
            after = children[-1]
    yield {'type': 'complete', 'count': count}


def export_snapshot(desk, case_id, destination, batch_size=100):
    """Replace the destination only after the read transaction and file finish."""
    destination = Path(destination)
    temporary = None
    try:
        with closing(snapshot_records(desk, case_id, batch_size)) as records:
            with NamedTemporaryFile(mode='w', encoding='utf-8', dir=destination.parent,
                                    prefix='.suspensions-', delete=False) as output:
                temporary = Path(output.name)
                for record in records:
                    output.write(json.dumps(record) + '\n')
        os.replace(temporary, destination)
    finally:
        if temporary is not None:
            temporary.unlink(missing_ok=True)


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--case', required=True)
    parser.add_argument('--output', type=Path, required=True)
    args = parser.parse_args()
    desk = configured(Store())
    if desk is None:
        parser.error("Configure the local review database and desk assignment.")
    try:
        export_snapshot(desk, args.case, args.output)
    except (PermissionError, ValueError) as error:
        parser.error(str(error))
