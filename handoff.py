"""Persist an analyst review proposal after the read-only evidence graph finishes."""
import argparse
import json
import os

import psycopg
from psycopg.types.json import Jsonb

from evidence import Store, run


def initialize(dsn):
    with psycopg.connect(dsn) as connection:
        connection.execute("""
            CREATE TABLE IF NOT EXISTS analyst_review_proposals (
                tenant_id text NOT NULL,
                case_id text NOT NULL,
                run_id text NOT NULL,
                trace jsonb NOT NULL,
                PRIMARY KEY (tenant_id, case_id, run_id),
                CHECK (trace ? 'case_id' AND trace->>'case_id' = case_id)
            )
        """)


class ReviewDesk:
    """Bind one worker to its trusted tenant, authorized cases and evidence source."""

    def __init__(self, dsn, tenant_id, allowed_cases, source):
        self.dsn = dsn
        self.tenant_id = tenant_id
        self.allowed_cases = frozenset(allowed_cases)
        self.source = source
        if not tenant_id or not self.allowed_cases:
            raise ValueError("Configure a synthetic tenant and at least one allowed case.")

    def authorize(self, case_id):
        if case_id not in self.allowed_cases:
            raise PermissionError("Case is outside the desk assignment.")

    def propose(self, case_id, run_id):
        self.authorize(case_id)
        result = run(self.source, case_id, evaluation_run=run_id)
        key = (self.tenant_id, case_id, run_id)
        with psycopg.connect(self.dsn) as connection:
            inserted = connection.execute("""
                INSERT INTO analyst_review_proposals (tenant_id, case_id, run_id, trace)
                VALUES (%s, %s, %s, %s)
                ON CONFLICT (tenant_id, case_id, run_id) DO NOTHING RETURNING 1
            """, (*key, Jsonb(result))).fetchone()
            if not inserted:
                original = self._read(connection, key)
                if original != result:
                    raise ValueError("Review evidence changed. Create a new review revision.")
        return bool(inserted)

    @staticmethod
    def _read(connection, key):
        row = connection.execute("""
            SELECT trace FROM analyst_review_proposals
            WHERE tenant_id = %s AND case_id = %s AND run_id = %s
        """, key).fetchone()
        return row[0] if row else None

    def saved(self, case_id, run_id):
        self.authorize(case_id)
        with psycopg.connect(self.dsn) as connection:
            return self._read(connection, (self.tenant_id, case_id, run_id))


def configured(source):
    """Only operators set these values; requests can select an allowed case."""
    dsn = os.getenv("REVIEW_DATABASE_URL")
    if not dsn:
        return None
    tenant = os.getenv("REVIEW_TENANT", "")
    allowed = [s.strip() for s in os.getenv("REVIEW_CASES", "").split(",") if s.strip()]
    return ReviewDesk(dsn, tenant, allowed, source)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action", choices=("init", "propose", "show"))
    parser.add_argument("--case", default="case-001")
    parser.add_argument("--revision", default="desk-v1")
    args = parser.parse_args()
    desk = configured(Store())
    if desk is None:
        parser.error("Set REVIEW_DATABASE_URL, REVIEW_TENANT and REVIEW_CASES.")
    if args.action == "init":
        initialize(desk.dsn)
    elif args.action == "propose":
        created = desk.propose(args.case, args.revision)
        print(json.dumps({"created": created, "case": args.case, "revision": args.revision}))
    else:
        print(json.dumps(desk.saved(args.case, args.revision), indent=2))
