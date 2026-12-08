"""Inspect or redrive a suspended escalation for a trusted local operator."""
import argparse
import json
import os

import psycopg

from evidence import Store
from handoff import RevisionConflict, configured
from notification_worker import MAX_FAILURES


def redrive(desk, case_id, child_id, generation, request_id, actor, reason):
    desk.authorize(case_id)
    if generation < 0 or not all(s and s.strip() for s in (child_id, request_id, actor, reason)):
        raise ValueError("Supply a nonnegative generation and a nonempty child, request ID, actor and reason.")
    key = (desk.tenant_id, case_id, child_id)
    with psycopg.connect(desk.dsn) as conn:
        current = conn.execute("""SELECT escalated_at, notification_failures, notification_acked_at
            FROM analyst_correction_inbox WHERE (tenant_id,case_id,child_id)=(%s,%s,%s)
            FOR UPDATE""", key).fetchone()
        if current is None:
            raise RevisionConflict("Unknown notification for this assignment.")
        existing = conn.execute("""SELECT generation,actor,reason FROM analyst_notification_redrives
            WHERE (tenant_id,case_id,child_id,request_id)=(%s,%s,%s,%s)""", (*key, request_id)).fetchone()
        if existing is not None:
            if existing != (generation, actor, reason):
                raise RevisionConflict("The request ID already has different redrive details.")
            return 'replayed'
        escalated, failures, acknowledged = current
        if escalated is None or failures < MAX_FAILURES or acknowledged is not None:
            raise RevisionConflict("Only a suspended, unacknowledged escalation may be redriven.")
        expected = conn.execute("""SELECT count(*) FROM analyst_notification_redrives
            WHERE (tenant_id,case_id,child_id)=(%s,%s,%s)""", key).fetchone()[0]
        if generation != expected:
            raise RevisionConflict("The requested suspension generation is stale.")
        conn.execute("""INSERT INTO analyst_notification_redrives
            (tenant_id,case_id,child_id,generation,request_id,actor,reason,prior_failures)
            VALUES (%s,%s,%s,%s,%s,%s,%s,%s)""", (*key, generation, request_id, actor, reason, failures))
        conn.execute("""UPDATE analyst_correction_inbox SET notification_failures=0, notification_due_at=NULL
            WHERE (tenant_id,case_id,child_id)=(%s,%s,%s)""", key)
        return 'redriven'


def inspect_notification(desk, case_id, child_id):
    desk.authorize(case_id)
    key = (desk.tenant_id, case_id, child_id)
    with psycopg.connect(desk.dsn, row_factory=psycopg.rows.dict_row) as conn:
        conn.execute('SET TRANSACTION ISOLATION LEVEL REPEATABLE READ READ ONLY')
        state = conn.execute("""SELECT escalated_at,notification_failures,notification_due_at,
            notification_acked_at FROM analyst_correction_inbox WHERE (tenant_id,case_id,child_id)=(%s,%s,%s)""",
            key).fetchone()
        if state is None:
            raise RevisionConflict("Unknown notification for this assignment.")
        history = conn.execute("""SELECT generation,request_id,actor,reason,prior_failures,recorded_at
            FROM analyst_notification_redrives WHERE (tenant_id,case_id,child_id)=(%s,%s,%s)
            ORDER BY generation""", key).fetchall()
    return {**state, 'generation': len(history), 'redrives': history}


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('action', choices=['inspect', 'redrive'])
    parser.add_argument('--case', required=True)
    parser.add_argument('--child', required=True)
    parser.add_argument('--generation', type=int)
    parser.add_argument('--request-id')
    parser.add_argument('--reason')
    args = parser.parse_args()
    desk = configured(Store())
    if desk is None:
        parser.error("Configure REVIEW_DATABASE_URL, REVIEW_TENANT and REVIEW_CASES.")
    if args.action == 'inspect':
        result = inspect_notification(desk, args.case, args.child)
    else:
        actor = os.environ.get('REVIEW_OPERATOR')
        if not actor or args.generation is None or not args.request_id or not args.reason:
            parser.error("Set REVIEW_OPERATOR and supply --generation, --request-id and --reason.")
        result = redrive(desk, args.case, args.child, args.generation, args.request_id, actor, args.reason)
    print(json.dumps(result, default=str))
