"""Persist an analyst review proposal after the read-only evidence graph finishes."""
import argparse
import json
import os

import psycopg
from psycopg.types.json import Jsonb

from evidence import Store, digest, run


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

        connection.execute('''
            CREATE TABLE IF NOT EXISTS analyst_review_revisions (
                tenant_id text NOT NULL,
                case_id text NOT NULL,
                parent_id text NOT NULL,
                child_id text NOT NULL,
                PRIMARY KEY (tenant_id, case_id, parent_id),
                UNIQUE (tenant_id, case_id, child_id),
                CHECK (parent_id <> child_id),
                FOREIGN KEY (tenant_id, case_id, parent_id)
                    REFERENCES analyst_review_proposals (tenant_id, case_id, run_id),
                FOREIGN KEY (tenant_id, case_id, child_id)
                    REFERENCES analyst_review_proposals (tenant_id, case_id, run_id)
            )
        ''')

        connection.execute("""
            CREATE TABLE IF NOT EXISTS analyst_review_acks (
                tenant_id text NOT NULL,
                case_id text NOT NULL,
                run_id text NOT NULL,
                trace_sha256 text NOT NULL,
                analyst text NOT NULL,
                PRIMARY KEY (tenant_id, case_id, run_id),
                FOREIGN KEY (tenant_id, case_id, run_id)
                    REFERENCES analyst_review_proposals (tenant_id, case_id, run_id)
            )
        """)


class RevisionConflict(ValueError):
    """A revision conflicts with the committed review chain."""


class MissingParent(RevisionConflict):
    """The caller may redeliver this correction after its parent arrives."""


def evidence_inputs(trace):
    # Compare the admitted facts, independent of callback identifiers and model version.
    facts = {key: trace.get(key) for key in ("case_id", "cutoff", "filing")}
    for key in ("history", "payments", "policies"):
        rows = trace.get(key)
        facts[key] = None if rows is None else sorted(rows, key=lambda row: row["id"])
    # Before exact-capture provenance was recorded, recover the ID from the stored payment rows.
    payment_ids = {r["payment_id"] for r in (trace.get("payments") or []) if "payment_id" in r}
    facts["expected_payment_id"] = trace.get("expected_payment_id") or (
        next(iter(payment_ids)) if len(payment_ids) == 1 else None)
    return facts


def settlement(draft):
    for claim in draft["claims"]:
        if claim["type"] == "settled_capture":
            return claim["value"]
    return None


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

    def revise(self, case_id, parent_id, child_id):
        """Append changed evidence to one immutable parent. Exactly one successor wins."""
        self.authorize(case_id)
        if not parent_id or not child_id or parent_id == child_id:
            raise ValueError("Use two distinct, nonempty revision IDs.")
        result = run(self.source, case_id, evaluation_run=child_id)
        with psycopg.connect(self.dsn) as connection:
            return self._append_revision(connection, case_id, parent_id, child_id, result)

    def _append_revision(self, connection, case_id, parent_id, child_id, result):
        """Persist an internally generated trace inside the caller's transaction."""
        scope = (self.tenant_id, case_id)
        with connection.transaction():
            parent = connection.execute("""
                SELECT trace FROM analyst_review_proposals
                WHERE tenant_id = %s AND case_id = %s AND run_id = %s FOR UPDATE
            """, (*scope, parent_id)).fetchone()
            if not parent:
                raise MissingParent("Parent revision is unavailable for this assignment.")
            existing = connection.execute("""
                SELECT child_id FROM analyst_review_revisions
                WHERE tenant_id = %s AND case_id = %s AND parent_id = %s
            """, (*scope, parent_id)).fetchone()
            if existing:
                if existing[0] == child_id and self._read(connection, (*scope, child_id)) == result:
                    return False
                raise RevisionConflict("The parent already has a different successor or trace.")
            if evidence_inputs(parent[0]) == evidence_inputs(result):
                raise RevisionConflict("The admitted evidence is unchanged.")
            created = connection.execute("""
                INSERT INTO analyst_review_proposals (tenant_id, case_id, run_id, trace)
                VALUES (%s, %s, %s, %s) ON CONFLICT DO NOTHING RETURNING 1
            """, (*scope, child_id, Jsonb(result))).fetchone()
            if not created:
                raise RevisionConflict("That successor ID already belongs to an existing review.")
            connection.execute("""
                INSERT INTO analyst_review_revisions (tenant_id, case_id, parent_id, child_id)
                VALUES (%s, %s, %s, %s)
            """, (*scope, parent_id, child_id))
        return True

    def acknowledge(self, case_id, revision, trace_sha256, analyst):
        """Record receipt of this exact trace while the revision is still current."""
        self.authorize(case_id)
        if not analyst or not analyst.strip():
            raise ValueError("A configured analyst identity is required.")
        key = (self.tenant_id, case_id, revision)
        with psycopg.connect(self.dsn) as connection:
            # Revision appends and ACKs serialize on the same parent row.
            row = connection.execute("""
                SELECT trace FROM analyst_review_proposals
                WHERE tenant_id = %s AND case_id = %s AND run_id = %s FOR UPDATE
            """, key).fetchone()
            if not row or digest(row[0]) != trace_sha256:
                raise RevisionConflict("The revision or trace digest does not match this assignment.")
            successor = connection.execute("""
                SELECT 1 FROM analyst_review_revisions
                WHERE tenant_id = %s AND case_id = %s AND parent_id = %s
            """, key).fetchone()
            if successor:
                raise RevisionConflict("This revision was superseded. Read the current trace first.")
            created = connection.execute("""
                INSERT INTO analyst_review_acks (tenant_id, case_id, run_id, trace_sha256, analyst)
                VALUES (%s, %s, %s, %s, %s) ON CONFLICT DO NOTHING RETURNING 1
            """, (*key, trace_sha256, analyst)).fetchone()
            if not created:
                prior = connection.execute("""
                    SELECT trace_sha256, analyst FROM analyst_review_acks
                    WHERE tenant_id = %s AND case_id = %s AND run_id = %s
                """, key).fetchone()
                if prior != (trace_sha256, analyst):
                    raise RevisionConflict("A different analyst already acknowledged this revision.")
            return bool(created)

    def history(self, case_id):
        """List only this assignment, including pre-migration proposals as unlinked roots."""
        self.authorize(case_id)
        with psycopg.connect(self.dsn) as connection:
            rows = connection.execute("""
                SELECT p.run_id, r.parent_id, p.trace, a.analyst
                FROM analyst_review_proposals AS p LEFT JOIN analyst_review_revisions AS r
                  ON (p.tenant_id, p.case_id, p.run_id) = (r.tenant_id, r.case_id, r.child_id)
                LEFT JOIN analyst_review_acks AS a
                  ON (p.tenant_id, p.case_id, p.run_id) = (a.tenant_id, a.case_id, a.run_id)
                WHERE p.tenant_id = %s AND p.case_id = %s ORDER BY p.run_id
            """, (self.tenant_id, case_id)).fetchall()
        # Legacy independent roots retain lexical order. Follow committed edges
        # inside each chain even when opaque revision names sort differently.
        children = {row[1]: row for row in rows if row[1] is not None}
        history = []
        for root in rows:
            if root[1] is not None:
                continue
            row = root
            while row is not None:
                name, parent, trace, analyst = row
                history.append({"revision": name, "parent": parent, "status": trace["draft"]["status"],
                                "settlement": settlement(trace["draft"]), "trace_sha256": digest(trace),
                                "acknowledged_by": analyst})
                row = children.get(name)
        return history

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
    parser.add_argument("action", choices=("init", "propose", "show", "revise", "history", "ack"))
    parser.add_argument("--case", default="case-001")
    parser.add_argument("--revision", default="desk-v1")
    parser.add_argument("--parent", help="expected parent revision for revise")
    parser.add_argument("--case-fixture", help="trusted local JSON array of synthetic case records")
    parser.add_argument("--trace-sha256", help="digest displayed for the exact saved revision")
    args = parser.parse_args()
    if args.case_fixture:
        with open(args.case_fixture, encoding="utf-8") as source:
            desk = configured(Store(json.load(source)))
    else:
        desk = configured(Store())
    if desk is None:
        parser.error("Set REVIEW_DATABASE_URL, REVIEW_TENANT and REVIEW_CASES.")
    if args.action == "init":
        initialize(desk.dsn)
    elif args.action == "propose":
        created = desk.propose(args.case, args.revision)
        print(json.dumps({"created": created, "case": args.case, "revision": args.revision}))
    elif args.action == "revise":
        if not args.parent:
            parser.error("revise requires --parent")
        print(json.dumps({"created": desk.revise(args.case, args.parent, args.revision)}))
    elif args.action == "ack":
        if not args.trace_sha256 or not os.getenv("REVIEW_ANALYST"):
            parser.error("ack requires --trace-sha256 and a configured REVIEW_ANALYST.")
        try:
            created = desk.acknowledge(args.case, args.revision, args.trace_sha256, os.environ["REVIEW_ANALYST"])
        except RevisionConflict as error:
            parser.exit(2, str(error) + "\n")
        print(json.dumps({"created": created, "revision": args.revision, "trace_sha256": args.trace_sha256}))
    elif args.action == "history":
        print(json.dumps(desk.history(args.case), indent=2))
    else:
        print(json.dumps(desk.saved(args.case, args.revision), indent=2))
