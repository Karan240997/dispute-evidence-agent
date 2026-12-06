"""Deliver historical escalation receipts to a local, idempotent notification simulator."""
import argparse
from contextlib import closing
import json
from pathlib import Path
import sqlite3

import psycopg

from evidence import Store
from handoff import configured


class LocalReceiver:
    def __init__(self, path):
        self.path = Path(path)
        with closing(sqlite3.connect(self.path)) as conn, conn:
            conn.execute("""CREATE TABLE IF NOT EXISTS escalation_events (
                tenant_id TEXT NOT NULL, case_id TEXT NOT NULL, child_id TEXT NOT NULL,
                PRIMARY KEY (tenant_id, case_id, child_id))""")

    def accept(self, tenant_id, case_id, child_id):
        """Returning successfully means the receiver has committed the event key."""
        with closing(sqlite3.connect(self.path)) as conn, conn:
            result = conn.execute("""INSERT INTO escalation_events VALUES (?, ?, ?)
                ON CONFLICT (tenant_id, case_id, child_id) DO NOTHING""",
                (tenant_id, case_id, child_id))
            return result.rowcount == 1


def deliver_one(desk, case_id, receiver):
    desk.authorize(case_id)
    with psycopg.connect(desk.dsn) as conn:
        row = conn.execute("""SELECT child_id FROM analyst_correction_inbox
            WHERE tenant_id=%s AND case_id=%s AND escalated_at IS NOT NULL
              AND notification_acked_at IS NULL
            ORDER BY escalated_at, sequence_id LIMIT 1 FOR UPDATE SKIP LOCKED""",
            (desk.tenant_id, case_id)).fetchone()
        if row is None:
            return None
        key = (desk.tenant_id, case_id, row[0])
        created = receiver.accept(*key)
        conn.execute("""UPDATE analyst_correction_inbox SET notification_acked_at=CURRENT_TIMESTAMP
            WHERE (tenant_id,case_id,child_id)=(%s,%s,%s)""", key)
        return 'delivered' if created else 'acknowledged_replay'


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--receiver', type=Path, required=True, help='Stable local SQLite file shared by workers')
    parser.add_argument('--case', required=True)
    parser.add_argument('--limit', type=int, default=25)
    args = parser.parse_args()
    desk = configured(Store())
    if desk is None or args.limit < 1:
        parser.error('Configure the review desk and a positive limit.')
    desk.authorize(args.case)
    receiver = LocalReceiver(args.receiver)
    counts = {'delivered': 0, 'acknowledged_replay': 0}
    for _ in range(args.limit):
        status = deliver_one(desk, args.case, receiver)
        if status is None:
            break
        counts[status] += 1
    print(json.dumps(counts))
