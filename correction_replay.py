"""Replay all six arrival orders of three synthetic corrections against PostgreSQL."""
import itertools
import json
import os
from uuid import uuid4

import psycopg
from psycopg import sql

from evidence import Store
from handoff import MissingParent, ReviewDesk, RevisionConflict, initialize
from revision_demo import CASE, corrected_store

# Deliberately different from lexical order. The third correction decreases
# the capture amount, so sorting by amount cannot reconstruct this history.
IDS = ["root", "z-first", "a-second", "m-final"]
DELTAS = [0, 17, 41, 12]


def replay(dsn, tenant, order):
    def desk(step=0):
        source = corrected_store(DELTAS[step]) if step else Store()
        return ReviewDesk(dsn, tenant, [CASE], source)

    def deliver(step):
        return desk(step).revise(CASE, IDS[step - 1], IDS[step])

    reader = desk()
    reader.propose(CASE, IDS[0])
    initial = reader.history(CASE)[0]
    reader.acknowledge(CASE, IDS[0], initial["trace_sha256"], "first-analyst")
    deferred = []
    for step in order:
        try:
            assert deliver(step)
        except MissingParent:
            deferred.append(step)
            assert reader.saved(CASE, IDS[step]) is None

    # Replay in original arrival order. Only the database can tell us whether
    # a predecessor has committed. Refuse to spin on a permanently missing root.
    pending = deferred.copy()
    while pending:
        waiting = []
        for step in pending:
            try:
                assert deliver(step)
            except MissingParent:
                waiting.append(step)
        assert len(waiting) < len(pending), "redelivery made no progress"
        pending = waiting
    for step in reversed(order):
        assert deliver(step) is False

    reader = desk()
    history = reader.history(CASE)
    assert [row["revision"] for row in history] == IDS
    assert [row["parent"] for row in history] == [None, *IDS[:-1]]
    amount, currency = initial["settlement"]
    assert [r["settlement"] for r in history] == [[amount + delta, currency] for delta in DELTAS]
    assert [row["acknowledged_by"] for row in history] == ["first-analyst", None, None, None]
    stale = 0
    for row in history[:-1]:
        try:
            reader.acknowledge(CASE, row["revision"], row["trace_sha256"], "later-analyst")
        except RevisionConflict:
            stale += 1
    assert stale == 3
    tip = history[-1]
    assert reader.acknowledge(CASE, tip["revision"], tip["trace_sha256"], "later-analyst")
    assert not reader.acknowledge(CASE, tip["revision"], tip["trace_sha256"], "later-analyst")
    final = desk().history(CASE)
    assert [r["acknowledged_by"] for r in final] == ["first-analyst", None, None, "later-analyst"]
    return {"arrival_order": list(order), "deferred": deferred, "duplicate_corrections": len(order),
            "stale_receipts_rejected": stale, "final_settlement_minor": final[-1]["settlement"][0]}


def drill(dsn):
    if not __debug__:
        raise RuntimeError("Run this assertion-based drill without optimization.")
    initialize(dsn)
    runs = []
    for order in itertools.permutations((1, 2, 3)):
        tenant = "correction-drill-" + uuid4().hex
        try:
            runs.append(replay(dsn, tenant, order))
        finally:
            with psycopg.connect(dsn) as conn:
                for table in ("analyst_review_acks", "analyst_review_revisions", "analyst_review_proposals"):
                    conn.execute(sql.SQL("DELETE FROM {} WHERE tenant_id = %s").format(sql.Identifier(table)), (tenant,))
    return {"runs": runs, "deferred_then_recovered": sum(len(r["deferred"]) for r in runs),
            "duplicate_corrections": sum(r["duplicate_corrections"] for r in runs),
            "stale_receipts_rejected": sum(r["stale_receipts_rejected"] for r in runs)}


if __name__ == "__main__":
    print(json.dumps(drill(os.environ["REVIEW_DATABASE_URL"]), indent=2))
