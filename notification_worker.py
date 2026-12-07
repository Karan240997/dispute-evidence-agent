"""Deliver historical escalation receipts to a local, idempotent notification simulator."""
import argparse
from contextlib import closing
import json
from pathlib import Path
import sqlite3

import psycopg

from evidence import Store
from handoff import configured


MAX_FAILURES = 3


class LocalReceiver:
    def __init__(self, path):
        self.path = Path(path)

    def accept(self, tenant_id, case_id, child_id):
        """Returning successfully means the receiver has committed the event key."""
        with closing(sqlite3.connect(self.path)) as conn, conn:
            conn.execute("""CREATE TABLE IF NOT EXISTS escalation_events (
                tenant_id TEXT NOT NULL, case_id TEXT NOT NULL, child_id TEXT NOT NULL,
                PRIMARY KEY (tenant_id, case_id, child_id))""")
            result = conn.execute("""INSERT INTO escalation_events VALUES (?, ?, ?)
                ON CONFLICT (tenant_id, case_id, child_id) DO NOTHING""",
                (tenant_id, case_id, child_id))
            return result.rowcount == 1


def deliver_one(desk, case_id, receiver):
    desk.authorize(case_id)
    with psycopg.connect(desk.dsn) as conn:
        row = conn.execute("""SELECT child_id, notification_failures FROM analyst_correction_inbox
            WHERE tenant_id=%s AND case_id=%s AND escalated_at IS NOT NULL
              AND notification_acked_at IS NULL AND notification_failures < %s
              AND (notification_due_at IS NULL OR notification_due_at <= CURRENT_TIMESTAMP)
            ORDER BY escalated_at, sequence_id LIMIT 1 FOR UPDATE SKIP LOCKED""",
            (desk.tenant_id, case_id, MAX_FAILURES)).fetchone()
        if row is None:
            return None
        key = (desk.tenant_id, case_id, row[0])
        try:
            created = receiver.accept(*key)
        except (OSError, sqlite3.OperationalError):
            failures = row[1] + 1
            delay_seconds = 30 * failures if failures < MAX_FAILURES else None
            conn.execute("""UPDATE analyst_correction_inbox SET notification_failures=%s,
                notification_due_at=clock_timestamp() + %s * interval '1 second'
                WHERE (tenant_id,case_id,child_id)=(%s,%s,%s)""", (failures, delay_seconds, *key))
            return 'deferred' if failures < MAX_FAILURES else 'suspended'
        conn.execute("""UPDATE analyst_correction_inbox SET notification_acked_at=CURRENT_TIMESTAMP,
            notification_due_at=NULL
            WHERE (tenant_id,case_id,child_id)=(%s,%s,%s)""", key)
        return 'delivered' if created else 'acknowledged_replay'


def delivery_status(desk, case_id):
    """Inspect pending work for this assignment without contacting the receiver."""
    desk.authorize(case_id)
    with psycopg.connect(desk.dsn) as conn:
        row = conn.execute("""SELECT
                count(*) FILTER (WHERE notification_failures < %s AND
                    (notification_due_at IS NULL OR notification_due_at <= CURRENT_TIMESTAMP)),
                count(*) FILTER (WHERE notification_failures < %s AND notification_due_at > CURRENT_TIMESTAMP),
                count(*) FILTER (WHERE notification_failures >= %s),
                min(child_id) FILTER (WHERE notification_failures >= %s)
            FROM analyst_correction_inbox WHERE tenant_id=%s AND case_id=%s
              AND escalated_at IS NOT NULL AND notification_acked_at IS NULL""",
            (MAX_FAILURES, MAX_FAILURES, MAX_FAILURES, MAX_FAILURES, desk.tenant_id, case_id)).fetchone()
    return dict(ready=row[0], deferred=row[1], suspended=row[2], inspect_suspended=row[3])


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--receiver', type=Path, help='Stable local SQLite file shared by workers')
    parser.add_argument('--case', required=True)
    parser.add_argument('--limit', type=int, default=25)
    parser.add_argument('--status', action='store_true', help='Read queue health without sending')
    args = parser.parse_args()
    desk = configured(Store())
    if desk is None or args.limit < 1:
        parser.error('Configure the review desk and a positive limit.')
    desk.authorize(args.case)
    if args.status:
        print(json.dumps(delivery_status(desk, args.case)))
        raise SystemExit(0)
    if args.receiver is None:
        parser.error('Specify a receiver file to deliver notifications.')
    receiver = LocalReceiver(args.receiver)
    counts = {'delivered': 0, 'acknowledged_replay': 0, 'deferred': 0, 'suspended': 0}
    for _ in range(args.limit):
        status = deliver_one(desk, args.case, receiver)
        if status is None:
            break
        counts[status] += 1
    print(json.dumps(counts))
