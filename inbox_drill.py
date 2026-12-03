"""Show which process owns redelivery of an accepted synthetic correction."""
from concurrent.futures import ThreadPoolExecutor
import json
import os
from pathlib import Path
import subprocess
import sys
from uuid import uuid4

import psycopg
from psycopg import sql

from correction_inbox import apply_ready, enqueue, initialize_inbox
from evidence import Store
from handoff import ReviewDesk, RevisionConflict
from revision_demo import CASE, corrected_store


def desk(tenant, delta=0):
    return ReviewDesk(os.environ['REVIEW_DATABASE_URL'], tenant, [CASE],
                      corrected_store(delta) if delta else Store())


def child(cut, tenant):
    if cut == 'after-receipt':
        assert enqueue(desk(tenant, 17), CASE, 'original', 'correction')
    elif cut == 'before-commit':
        reader = desk(tenant)
        with psycopg.connect(reader.dsn) as conn, conn.transaction():
            assert apply_ready(reader, CASE, conn) == {'revision': 'correction', 'state': 'applied'}
            os._exit(73)
    else:
        raise ValueError(cut)
    os._exit(73)


def crash(cut, tenant):
    result = subprocess.run([sys.executable, str(Path(__file__).resolve()), cut, tenant], timeout=30)
    assert result.returncode == 73, (cut, result.returncode)


def drain(tenant):
    worker = desk(tenant)
    with psycopg.connect(worker.dsn, autocommit=True) as conn:
        return apply_ready(worker, CASE, conn)


def drill():
    if not __debug__:
        raise RuntimeError('Run with assertions enabled')
    tenant = 'inbox-' + uuid4().hex
    other = tenant + '-other'
    reader = desk(tenant)
    initialize_inbox(reader.dsn)
    try:
        crash('after-receipt', tenant)
        assert not enqueue(desk(tenant, 17), CASE, 'original', 'correction')
        try:
            enqueue(desk(tenant, 18), CASE, 'original', 'correction')
        except RevisionConflict:
            pass
        else:
            raise AssertionError('A changed command reused an accepted child ID')
        desk(other).propose(CASE, 'original')
        assert drain(other) is None and drain(tenant) is None
        reader.propose(CASE, 'original')
        original = reader.history(CASE)[0]
        reader.acknowledge(CASE, 'original', original['trace_sha256'], 'synthetic-analyst')
        crash('before-commit', tenant)
        assert reader.saved(CASE, 'correction') is None
        with ThreadPoolExecutor(max_workers=2) as pool:
            outcomes = list(pool.map(drain, [tenant, tenant]))
        assert outcomes.count({'revision': 'correction', 'state': 'applied'}) == 1
        assert outcomes.count(None) == 1
        assert enqueue(desk(tenant, 41), CASE, 'original', 'sibling')
        assert drain(tenant) == {'revision': 'sibling', 'state': 'conflict'}
        assert drain(tenant) is None and reader.saved(CASE, 'sibling') is None
        assert desk(other).saved(CASE, 'correction') is None
        history = {r['revision']: r for r in reader.history(CASE)}
        assert set(history) == {'original', 'correction'}
        assert history['original']['acknowledged_by'] == 'synthetic-analyst'
        assert history['correction']['acknowledged_by'] is None
        base, currency = original['settlement']
        assert history['correction']['settlement'] == [base + 17, currency]
        return {'process_exits': 2, 'replacement_consumers': 2, 'new_revisions': 1,
                'conflicting_siblings_held': 1, 'unchanged_prior_receipts': 1,
                'cross_tenant_successors': 0}
    finally:
        with psycopg.connect(reader.dsn) as conn:
            for table in ('analyst_correction_inbox', 'analyst_review_acks',
                          'analyst_review_revisions', 'analyst_review_proposals'):
                conn.execute(sql.SQL('DELETE FROM {} WHERE tenant_id IN (%s,%s)').format(
                    sql.Identifier(table)), (tenant, other))


if __name__ == '__main__':
    if len(sys.argv) == 3:
        child(*sys.argv[1:])
    else:
        print(json.dumps(drill(), indent=2))
