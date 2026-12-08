"""Durable internal inbox for synthetic evidence-worker corrections."""
import argparse
import json

import psycopg
from psycopg.types.json import Jsonb

from evidence import Store, run
from handoff import RevisionConflict, configured, initialize


def initialize_inbox(dsn):
    initialize(dsn)
    with psycopg.connect(dsn) as conn:
        conn.execute("""
            CREATE TABLE IF NOT EXISTS analyst_correction_inbox (
                tenant_id text NOT NULL, case_id text NOT NULL,
                child_id text NOT NULL, parent_id text NOT NULL, trace jsonb NOT NULL,
                sequence_id bigint GENERATED ALWAYS AS IDENTITY,
                state text NOT NULL DEFAULT 'waiting'
                    CHECK (state IN ('waiting', 'applied', 'conflict')),
                reason text,
                PRIMARY KEY (tenant_id, case_id, child_id),
                CHECK (parent_id <> child_id),
                CHECK (trace ? 'case_id' AND trace->>'case_id' = case_id)
            )
        """)
        # An old receipt has no trustworthy admission time. Leave it unknown.
        conn.execute('ALTER TABLE analyst_correction_inbox ADD COLUMN IF NOT EXISTS received_at timestamptz')
        conn.execute('ALTER TABLE analyst_correction_inbox ALTER COLUMN received_at SET DEFAULT CURRENT_TIMESTAMP')
        conn.execute('ALTER TABLE analyst_correction_inbox ADD COLUMN IF NOT EXISTS escalated_at timestamptz')
        conn.execute('ALTER TABLE analyst_correction_inbox ADD COLUMN IF NOT EXISTS notification_acked_at timestamptz')
        conn.execute("""ALTER TABLE analyst_correction_inbox
            ADD COLUMN IF NOT EXISTS notification_failures integer NOT NULL DEFAULT 0,
            ADD COLUMN IF NOT EXISTS notification_due_at timestamptz""")
        conn.execute("""CREATE INDEX IF NOT EXISTS analyst_notification_page_idx
            ON analyst_correction_inbox (tenant_id, case_id, child_id COLLATE "C")
            WHERE escalated_at IS NOT NULL AND notification_acked_at IS NULL""")
        conn.execute("""CREATE TABLE IF NOT EXISTS analyst_notification_redrives (
            tenant_id text NOT NULL, case_id text NOT NULL, child_id text NOT NULL,
            generation integer NOT NULL CHECK (generation >= 0), request_id text NOT NULL,
            actor text NOT NULL, reason text NOT NULL, prior_failures integer NOT NULL,
            recorded_at timestamptz NOT NULL DEFAULT clock_timestamp(),
            PRIMARY KEY (tenant_id, case_id, child_id, generation),
            UNIQUE (tenant_id, case_id, child_id, request_id),
            FOREIGN KEY (tenant_id, case_id, child_id)
                REFERENCES analyst_correction_inbox (tenant_id, case_id, child_id)
        )""")


def enqueue(desk, case_id, parent_id, child_id):
    """A committed receipt retains the admitted trace even if the source changes."""
    desk.authorize(case_id)
    if not child_id or not parent_id or child_id == parent_id:
        raise ValueError("Use distinct, nonempty revision IDs.")
    trace = run(desk.source, case_id, evaluation_run=child_id)
    key = (desk.tenant_id, case_id, child_id)
    with psycopg.connect(desk.dsn) as conn:
        created = conn.execute("""
            INSERT INTO analyst_correction_inbox (tenant_id, case_id, child_id, parent_id, trace)
            VALUES (%s,%s,%s,%s,%s) ON CONFLICT DO NOTHING RETURNING 1
        """, (*key, parent_id, Jsonb(trace))).fetchone()
        if not created:
            prior = conn.execute("""
                SELECT parent_id, trace FROM analyst_correction_inbox
                WHERE (tenant_id,case_id,child_id) = (%s,%s,%s)
            """, key).fetchone()
            if prior != (parent_id, trace):
                raise RevisionConflict("Correction ID already has different content.")
        return bool(created)


def apply_ready(desk, case_id, conn):
    """Process one eligible command in the transaction owned by the caller."""
    desk.authorize(case_id)
    with conn.transaction():
        row = conn.execute("""
            SELECT q.parent_id, q.child_id, q.trace FROM analyst_correction_inbox q
            JOIN analyst_review_proposals p
              ON (p.tenant_id,p.case_id,p.run_id) = (q.tenant_id,q.case_id,q.parent_id)
            WHERE q.tenant_id=%s AND q.case_id=%s AND q.state='waiting'
            ORDER BY q.sequence_id LIMIT 1 FOR UPDATE OF q SKIP LOCKED
        """, (desk.tenant_id, case_id)).fetchone()
        if row is None:
            return None
        parent, child, trace = row
        state, reason = 'applied', None
        try:
            desk._append_revision(conn, case_id, parent, child, trace)
        except RevisionConflict as error:
            state, reason = 'conflict', str(error)
        conn.execute("""
            UPDATE analyst_correction_inbox SET state=%s, reason=%s
            WHERE (tenant_id,case_id,child_id) = (%s,%s,%s)
        """, (state, reason, desk.tenant_id, case_id, child))
        return {'revision': child, 'state': state}


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('action', choices=['init', 'enqueue', 'drain'])
    parser.add_argument('--case', default='case-001')
    parser.add_argument('--parent')
    parser.add_argument('--revision')
    parser.add_argument('--case-fixture', help='Trusted local JSON case array')
    args = parser.parse_args()
    cases = None
    if args.case_fixture:
        with open(args.case_fixture, encoding='utf-8') as src:
            cases = json.load(src)
    desk = configured(Store(cases))
    if desk is None:
        parser.error('Set REVIEW_DATABASE_URL, REVIEW_TENANT and REVIEW_CASES.')
    if args.action == 'init':
        initialize_inbox(desk.dsn)
    elif args.action == 'enqueue':
        print(json.dumps({'created': enqueue(desk, args.case, args.parent, args.revision)}))
    else:
        with psycopg.connect(desk.dsn, autocommit=True) as conn:
            while result := apply_ready(desk, args.case, conn):
                print(json.dumps(result))
