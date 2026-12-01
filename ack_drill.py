"""Verify exact-trace acknowledgments in both orders and a concurrent callback race."""
from concurrent.futures import ThreadPoolExecutor
import json
import os
from threading import Barrier, Event
from uuid import uuid4

import psycopg
from psycopg import sql

from evidence import Store, digest
from handoff import ReviewDesk, RevisionConflict, initialize
from revision_demo import CASE, corrected_store


def drill(dsn):
    initialize(dsn)
    tenant = "ack-test-" + uuid4().hex
    desk = ReviewDesk(dsn, tenant, [CASE], Store())
    corrected = ReviewDesk(dsn, tenant, [CASE], corrected_store(17))
    analyst = "synthetic-analyst"
    orders = ["ack-first", "revision-first", "concurrent"]
    try:
        for base in orders:
            child = base + "-corrected"
            desk.propose(CASE, base)
            original_digest = digest(desk.saved(CASE, base))
            barrier, first = Barrier(2), Event()
            def append():
                barrier.wait(timeout=15)
                if base == "ack-first":
                    assert first.wait(15)
                try:
                    return corrected.revise(CASE, base, child)
                finally:
                    if base == "revision-first":
                        first.set()
            def callback():
                barrier.wait(timeout=15)
                if base == "revision-first":
                    assert first.wait(15)
                try:
                    return desk.acknowledge(CASE, base, original_digest, analyst)
                except RevisionConflict:
                    return False
                finally:
                    if base == "ack-first":
                        first.set()
            with ThreadPoolExecutor(2) as workers:
                revision_task = workers.submit(append)
                ack_task = workers.submit(callback)
                assert revision_task.result()
                committed_ack = ack_task.result()
            if base != "concurrent":
                assert committed_ack == (base == "ack-first")
            history = {r["revision"]:r for r in desk.history(CASE)}
            assert history[base]["acknowledged_by"] == (analyst if committed_ack else None)
            assert history[child]["acknowledged_by"] is None
            try:
                desk.acknowledge(CASE, base, original_digest, analyst)
            except RevisionConflict:
                pass
            else:
                raise AssertionError("Superseded ACK was accepted.")
            try:
                desk.acknowledge(CASE, child, original_digest, analyst)
            except RevisionConflict:
                pass
            else:
                raise AssertionError("Prior trace digest accepted on current revision.")
            current_digest = history[child]["trace_sha256"]
            assert desk.acknowledge(CASE, child, current_digest, analyst)
            assert not desk.acknowledge(CASE, child, current_digest, analyst)
        other = ReviewDesk(dsn, tenant + "-other", [CASE], Store())
        try:
            other.acknowledge(CASE, child, current_digest, analyst)
        except RevisionConflict:
            pass
        else:
            raise AssertionError("Another tenant acknowledged this trace.")
        return {"callback_orderings_checked": orders, "old_ack_inherited_by_successor": 0,
                "stale_ack_rejections": 3, "wrong_digest_rejections": 3,
                "successful_current_revision_receipts": 3, "duplicate_receipts_added": 0,
                "cross_tenant_ack_rejected": True}
    finally:
        with psycopg.connect(dsn) as connection:
            for table in ("analyst_review_acks", "analyst_review_revisions", "analyst_review_proposals"):
                connection.execute(sql.SQL("DELETE FROM {} WHERE tenant_id = %s").format(sql.Identifier(table)), (tenant,))


if __name__ == "__main__":
    print(json.dumps(drill(os.environ["REVIEW_DATABASE_URL"]), indent=2))
