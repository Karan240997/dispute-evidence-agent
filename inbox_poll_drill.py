"""Observe a running PostgreSQL worker before and after its missing parent arrives."""
import json
import os
import selectors
import subprocess
import sys
from pathlib import Path
from uuid import uuid4

import psycopg
from psycopg import sql

from correction_inbox import enqueue, initialize_inbox
from inbox_drill import CASE, desk

ROOT = Path(__file__).resolve().parent


def next_pass(selector, proc):
    if not selector.select(timeout=15):
        raise TimeoutError('Polling worker did not report another pass')
    return json.loads(proc.stdout.readline())[CASE]


def drill():
    tenant = 'poll-' + uuid4().hex
    other = tenant + '-other'
    reader = desk(tenant)
    initialize_inbox(reader.dsn)
    try:
        for parent, child, delta in [('root', 'first', 17), ('first', 'second', 29), ('absent', 'orphan', 45)]:
            assert enqueue(desk(tenant, delta), CASE, parent, child)
        # Model a known old receipt and a receipt from before the timestamp migration.
        with psycopg.connect(reader.dsn) as conn:
            conn.execute("""UPDATE analyst_correction_inbox
                SET received_at=CASE WHEN child_id='first' THEN NULL
                                     ELSE CURRENT_TIMESTAMP - interval '2 hours' END
                WHERE tenant_id=%s AND child_id IN ('first','orphan')""", (tenant,))
        desk(other).propose(CASE, 'root')
        env = dict(os.environ, REVIEW_TENANT=tenant, REVIEW_CASES=CASE)
        with subprocess.Popen([sys.executable, str(ROOT/'inbox_worker.py'), '--interval', '0.2',
                               '--batch-size', '1'], env=env, stdout=subprocess.PIPE, text=True) as proc:
            try:
                with selectors.DefaultSelector() as selector:
                    selector.register(proc.stdout, selectors.EVENT_READ)
                    initial = next_pass(selector, proc)
                    assert (initial['applied'], initial['missing'], initial['age_unknown'],
                            initial['overdue']) == (0, 3, 1, 1), initial
                    reader.propose(CASE, 'root')
                    applied_passes = 0
                    for _ in range(30):
                        state = next_pass(selector, proc)
                        assert state['applied'] <= 1 and state['conflict'] == 0
                        applied_passes += state['applied']
                        if applied_passes == 2:
                            break
                    assert applied_passes == 2 and state['missing'] == state['overdue'] == 1
                    assert state['inspect_first'] == {'revision': 'orphan', 'parent': 'absent'}
            finally:
                proc.terminate()
                proc.wait(timeout=10)
        assert reader.saved(CASE, 'second') and desk(other).saved(CASE, 'second') is None
        return dict(initial_missing=3, legacy_unknown_age=1, overdue_missing_parent=1,
                    successors_applied=2, per_case_batch_limit=1, cross_tenant_successors=0)
    finally:
        with psycopg.connect(reader.dsn) as conn:
            for table in ('analyst_correction_inbox', 'analyst_review_acks',
                          'analyst_review_revisions', 'analyst_review_proposals'):
                conn.execute(sql.SQL('DELETE FROM {} WHERE tenant_id IN (%s,%s)').format(
                    sql.Identifier(table)), (tenant, other))


if __name__ == '__main__':
    if not __debug__:
        raise RuntimeError('Run the drill with assertions enabled')
    print(json.dumps(drill(), indent=2))
