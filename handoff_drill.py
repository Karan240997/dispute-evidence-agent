"""Exercise duplicate handoffs against a real PostgreSQL database with spawned workers."""
import json
import multiprocessing
import os
import sys
import uuid

import psycopg

from evidence import Store, load
from handoff import ReviewDesk, initialize


CASE = "case-001"
REVISION = "desk-v1"


def worker(dsn, tenant, mode, gate, reports):
    desk = ReviewDesk(dsn, tenant, [CASE], Store())
    if gate is not None:
        gate.wait(timeout=30)
    inserted = desk.propose(CASE, REVISION)
    if mode == "crash_after_commit":
        # The database connection committed in propose(); no queue acknowledgment follows.
        os._exit(37 if inserted else 38)
    reports.put(inserted)


def run_drill(dsn):
    initialize(dsn)
    ctx = multiprocessing.get_context("spawn")
    prefix = "drill-" + uuid.uuid4().hex
    tenants = [prefix + suffix for suffix in ("-race", "-crash", "-isolated")]
    try:
        reports = ctx.Queue()
        barrier = ctx.Barrier(2)
        racers = [ctx.Process(target=worker, args=(dsn, tenants[0], "race", barrier, reports))
                  for _ in range(2)]
        for proc in racers:
            proc.start()
        for proc in racers:
            proc.join(45)
            if proc.exitcode != 0:
                raise RuntimeError(f"Concurrent worker failed: {proc.exitcode}")
        inserts = sum(reports.get(timeout=5) for _ in racers)
        assert inserts == 1

        crashed = ctx.Process(target=worker, args=(dsn, tenants[1], "crash_after_commit", None, None))
        crashed.start()
        crashed.join(45)
        assert crashed.exitcode == 37, "Worker did not exit after its first commit."
        fresh = ctx.Process(target=worker, args=(dsn, tenants[1], "redelivery", None, reports))
        fresh.start()
        fresh.join(45)
        assert fresh.exitcode == 0 and reports.get(timeout=5) is False
        source = Store()
        resumed = ReviewDesk(dsn, tenants[1], [CASE], source)
        original = resumed.saved(CASE, REVISION)
        assert original and original["draft"]["status"] == "draft"

        sibling = ReviewDesk(dsn, tenants[2], [CASE], source)
        assert sibling.saved(CASE, REVISION) is None
        # The same public case identifier can denote different records in a second tenant.
        separate_case = next(c for c in load("heldout_cases") if c["id"] == CASE)
        capture = next(r for r in separate_case["records"] if r["kind"] == "captured")
        capture["amount_minor"] += 17
        distinct = Store([separate_case])
        sibling = ReviewDesk(dsn, tenants[2], [CASE], distinct)
        assert sibling.propose(CASE, REVISION)
        assert sibling.saved(CASE, REVISION)["draft"] != original["draft"]
        assert resumed.saved(CASE, REVISION) == original

        denied = 0
        for action in (resumed.propose, resumed.saved):
            try:
                action("case-006", REVISION)
            except PermissionError:
                denied += 1
        assert denied == 2
        # Same key and revised evidence must never replace the original review.
        altered = ReviewDesk(dsn, tenants[1], [CASE], distinct)
        try:
            altered.propose(CASE, REVISION)
        except ValueError:
            pass
        else:
            raise AssertionError("Conflicting redelivery was accepted")
        assert resumed.saved(CASE, REVISION) == original

        with psycopg.connect(dsn) as connection:
            counts = dict(connection.execute("""
                SELECT tenant_id, COUNT(*) FROM analyst_review_proposals
                WHERE tenant_id = ANY(%s) GROUP BY tenant_id
            """, (tenants,)).fetchall())
            assert counts == {tenant: 1 for tenant in tenants}
            version = connection.info.server_version
        return {"database": "PostgreSQL", "server_version_num": version,
                "concurrent_workers": 2, "concurrent_insertions": inserts,
                "crash_exit_after_commit": crashed.exitcode, "rows_after_redelivery": counts[tenants[1]],
                "cross_case_calls_denied": denied, "cross_case_calls_attempted": 2,
                "cross_tenant_read_before_own_save": "empty", "same_case_id_independent_tenants": 2,
                "changed_replay_first_trace_preserved": True}
    finally:
        with psycopg.connect(dsn) as connection:
            connection.execute("DELETE FROM analyst_review_proposals WHERE tenant_id = ANY(%s)", (tenants,))


if __name__ == "__main__":
    if "REVIEW_DATABASE_URL" not in os.environ:
        sys.exit("Set REVIEW_DATABASE_URL to a disposable PostgreSQL database.")
    print(json.dumps(run_drill(os.environ["REVIEW_DATABASE_URL"]), indent=2))
