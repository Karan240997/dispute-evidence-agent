"""Compare complete maintenance sweeps over identical restored reports."""
from itertools import accumulate
import json
from pathlib import Path
from tempfile import TemporaryDirectory
from time import perf_counter_ns

from archive_restore import restore, verify
from late_review import preview
from maintenance_cursor import resume
from maintenance_cursor_drill import prepare


def stable_crossover(full, indexed):
    """First 1-based page after which indexed cumulative time never falls behind."""
    if not full or len(full) != len(indexed):
        raise ValueError("Expected equal nonempty timing series.")
    last_slower = max((i for i, (base, snap) in enumerate(
        zip(accumulate(full), accumulate(indexed)), 1) if snap > base), default=0)
    return last_slower + 1 if last_slower < len(full) else None


def sweep(source, pin, state, reports, snapshot, batch, *, run_page=resume):
    # Re-establish the scoped stage directory even for already-restored files.
    for dest, route, digest in reports:
        pair = preview(route)
        assert pair.late == digest
        restore(route, pair, dest)
    times, receipts = [], []
    while True:
        start = perf_counter_ns()
        receipt = run_page(source, pin, state, batch, snapshot=snapshot)
        times.append(perf_counter_ns() - start)
        receipts.append(receipt)
        assert receipt["batch"]["retired"] == receipt["batch"]["examined"] > 0
        if receipt["complete"]:
            break
    assert receipt["examined"] == len(reports)
    for dest, route, digest in reports:
        verify(dest.read_bytes(), route, digest)
    return receipts, dict(page_ns=times, total_ns=sum(times),
                          state_bytes=state.stat().st_size, verified=len(reports))


def experiment(size, batches=(8, 32), *, changed_ids=8):
    with TemporaryDirectory() as tmp:
        root = Path(tmp)
        source, pin, reports = prepare(root, size, changed_ids=changed_ids)
        trials = []
        for batch in batches:
            for order in (("full", "snapshot"), ("snapshot", "full")):
                result, pages = {}, []
                for mode in order:
                    state = root / f"{batch}-{order[0]}-{mode}.sqlite"
                    receipts, result[mode] = sweep(source, pin, state, reports,
                                                   mode == "snapshot", batch)
                    pages.append(receipts)
                assert pages[0] == pages[1]
                trials.append(dict(batch=batch, order=order, arms=result,
                                   stable_crossover_page=stable_crossover(
                                       result["full"]["page_ns"], result["snapshot"]["page_ns"])))
        return dict(assignments=size, pin=pin, inventory_bytes=source.stat().st_size,
                    report_bytes=sum(dest.stat().st_size for dest, _, _ in reports), trials=trials)


if __name__ == "__main__":
    print(json.dumps([experiment(size) for size in (64, 512)], indent=2))
