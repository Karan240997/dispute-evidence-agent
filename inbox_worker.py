"""Poll the trusted review assignment and expose missing-parent queue health."""
import argparse
import json
import math
import time

import psycopg

from correction_inbox import apply_ready
from evidence import Store
from handoff import configured


def escalate_overdue(desk, case_id, conn, overdue_seconds, limit):
    """Mark known-age missing parents once per scoped correction, as observed by this sweep."""
    desk.authorize(case_id)
    if overdue_seconds < 0 or limit < 1:
        raise ValueError("Set a nonnegative age and a positive batch limit.")
    rows = conn.execute("""
        WITH overdue AS (
            SELECT q.tenant_id, q.case_id, q.child_id FROM analyst_correction_inbox q
            WHERE q.tenant_id=%s AND q.case_id=%s AND q.state='waiting'
              AND q.escalated_at IS NULL
              AND q.received_at <= CURRENT_TIMESTAMP - %s * interval '1 second'
              AND NOT EXISTS (
                  SELECT 1 FROM analyst_review_proposals p
                  WHERE (p.tenant_id,p.case_id,p.run_id) = (q.tenant_id,q.case_id,q.parent_id)
              )
            ORDER BY q.received_at, q.sequence_id LIMIT %s FOR UPDATE OF q SKIP LOCKED
        )
        UPDATE analyst_correction_inbox q SET escalated_at=CURRENT_TIMESTAMP FROM overdue o
        WHERE (q.tenant_id,q.case_id,q.child_id) = (o.tenant_id,o.case_id,o.child_id)
        RETURNING q.child_id
    """, (desk.tenant_id, case_id, overdue_seconds, limit)).fetchall()
    return len(rows)


def waiting_report(desk, case_id, conn, overdue_seconds):
    """Summarize missing parents without returning stored evidence or touching receipts."""
    desk.authorize(case_id)
    row = conn.execute("""
        WITH missing AS (
            SELECT q.child_id, q.parent_id, q.received_at, q.sequence_id, q.escalated_at
            FROM analyst_correction_inbox q
            WHERE q.tenant_id=%s AND q.case_id=%s AND q.state='waiting'
              AND NOT EXISTS (
                  SELECT 1 FROM analyst_review_proposals p
                  WHERE (p.tenant_id,p.case_id,p.run_id) = (q.tenant_id,q.case_id,q.parent_id)
              )
        )
        SELECT count(*), count(*) FILTER (WHERE received_at IS NULL),
               count(*) FILTER (WHERE received_at <= CURRENT_TIMESTAMP - %s * interval '1 second'),
               count(*) FILTER (WHERE escalated_at IS NOT NULL),
               (SELECT jsonb_build_object('revision',child_id,'parent',parent_id)
                FROM missing ORDER BY received_at NULLS FIRST, sequence_id LIMIT 1)
        FROM missing
    """, (desk.tenant_id, case_id, overdue_seconds)).fetchone()
    return dict(missing=row[0], age_unknown=row[1], overdue=row[2], escalated_open=row[3], inspect_first=row[4])


def run_pass(desk, conn, batch_size, overdue_seconds):
    report = {}
    for case_id in sorted(desk.allowed_cases):
        counts = {'applied': 0, 'conflict': 0}
        for _ in range(batch_size):
            result = apply_ready(desk, case_id, conn)
            if result is None:
                break
            counts[result['state']] += 1
        counts['new_escalations'] = escalate_overdue(desk, case_id, conn, overdue_seconds, batch_size)
        report[case_id] = {**counts, **waiting_report(desk, case_id, conn, overdue_seconds)}
    return report


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--interval', type=float, default=5, help='Seconds between completed passes')
    parser.add_argument('--batch-size', type=int, default=25, help='Maximum commands per case per pass')
    parser.add_argument('--overdue-seconds', type=int, default=3600)
    parser.add_argument('--passes', type=int, help='Exit after this many passes (default: poll continuously)')
    args = parser.parse_args()
    if (not math.isfinite(args.interval) or args.interval <= 0 or args.batch_size < 1
            or args.overdue_seconds < 0 or (args.passes is not None and args.passes < 1)):
        parser.error('Set a positive finite interval, batch size and pass count, and a nonnegative overdue threshold.')
    desk = configured(Store())
    if desk is None:
        parser.error('Set REVIEW_DATABASE_URL, REVIEW_TENANT and REVIEW_CASES.')
    with psycopg.connect(desk.dsn, autocommit=True) as conn:
        count = 0
        while args.passes is None or count < args.passes:
            report = run_pass(desk, conn, args.batch_size, args.overdue_seconds)
            print(json.dumps(report, sort_keys=True), flush=True)
            count += 1
            if args.passes is None or count < args.passes:
                time.sleep(args.interval)


if __name__ == '__main__':
    main()
