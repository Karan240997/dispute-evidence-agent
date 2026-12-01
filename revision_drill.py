"""Race independent PostgreSQL connections against one immutable parent revision."""
from concurrent.futures import ThreadPoolExecutor
import json
import os
from threading import Barrier
from uuid import uuid4

import psycopg

from evidence import Store
from handoff import ReviewDesk, RevisionConflict, initialize
from revision_demo import CASE, corrected_store


def drill(dsn):
    initialize(dsn)
    tenant = "revision-test-" + uuid4().hex
    root = ReviewDesk(dsn, tenant, [CASE], Store())
    sync = Barrier(2)
    def competing(delta):
        contender = ReviewDesk(dsn, tenant, [CASE], corrected_store(delta))
        sync.wait(timeout=15)
        try:
            return contender.revise(CASE, "base", "candidate-" + str(delta))
        except RevisionConflict:
            return False
    try:
        root.propose(CASE, "base")
        original = root.saved(CASE, "base")
        try:
            root.revise(CASE, "base", "empty")
        except RevisionConflict:
            pass
        else:
            raise AssertionError("Unchanged evidence was accepted.")
        with ThreadPoolExecutor(2) as workers:
            won = list(workers.map(competing, [17, 23]))
        assert sum(won) == 1
        win = 17 if won[0] else 23
        winner = "candidate-" + str(win)
        winning_desk = ReviewDesk(dsn, tenant, [CASE], corrected_store(win))
        assert winning_desk.revise(CASE, "base", winner) is False
        assert root.saved(CASE, "base") == original
        wrong_source = ReviewDesk(dsn, tenant, [CASE], corrected_store(47))
        try:
            wrong_source.revise(CASE, "base", winner)
        except RevisionConflict:
            pass
        else:
            raise AssertionError("Changed retry overwrote the original.")
        rows = root.history(CASE)
        assert sorted(r["revision"] for r in rows) == sorted(["base", winner])
        assert next(r for r in rows if r["revision"] == winner)["parent"] == "base"
        assert winning_desk.saved(CASE, winner)["draft"]["claims"][1]["value"][0] == original["draft"]["claims"][1]["value"][0] + win
        other = ReviewDesk(dsn, tenant + "-other", [CASE], corrected_store(47))
        assert other.history(CASE) == []
        try:
            other.revise(CASE, "base", "other-tenant")
        except RevisionConflict:
            pass
        else:
            raise AssertionError("Linked to a parent in another tenant.")
        return {"concurrent_connections": 2, "accepted_successors": sum(won),
                "stale_writers_rejected": len(won) - sum(won), "stored_revisions": len(rows),
                "unchanged_evidence_rejected": True, "identical_retry_added_rows": 0,
                "conflicting_retry_rejected": True, "original_trace_preserved": True,
                "cross_tenant_history_rows": 0, "cross_tenant_parent_rejected": True}
    finally:
        with psycopg.connect(dsn) as c:
            c.execute("DELETE FROM analyst_review_revisions WHERE tenant_id = %s", (tenant,))
            c.execute("DELETE FROM analyst_review_proposals WHERE tenant_id = %s", (tenant,))


if __name__ == "__main__":
    print(json.dumps(drill(os.environ["REVIEW_DATABASE_URL"]), indent=2))
