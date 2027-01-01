"""Measure a refused cursor write and validate recovery under a smaller budget."""
from contextlib import closing
from itertools import accumulate
import json
from pathlib import Path
import sqlite3
from tempfile import TemporaryDirectory
from time import perf_counter_ns

from archive_restore import RESTORE_SCOPE, verify
from maintenance_cursor import resume
from maintenance_cursor_drill import prepare_counts
from suspension_stages import scoped_directory


def observed_state(state, reports):
    with closing(sqlite3.connect(state)) as reader:
        database = tuple(reader.iterdump())
    scopes = [scoped_directory(path, RESTORE_SCOPE, route.digest) is not None
              for path, route, _ in reports]
    return database, scopes


def trial(snapshot, warm):
    with TemporaryDirectory() as tmp:
        root = Path(tmp)
        counts = ([8] if warm else []) + [2048, 8, 8, 2048]
        inventory, pin, reports = prepare_counts(root, counts)
        sizes = [path.stat().st_size for path, _, _ in reports]
        offsets = [0, *accumulate(map(len, inventory.read_bytes().splitlines(keepends=True)))]
        state = root / "state.db"
        if warm:
            assert resume(inventory, pin, state, 1, snapshot=snapshot)["next_byte"] == offsets[1]
        with closing(sqlite3.connect(state)) as holder:
            holder.execute("BEGIN IMMEDIATE")
            before = observed_state(state, reports)
            start = perf_counter_ns()
            try:
                resume(inventory, pin, state, 16, snapshot=snapshot,
                       report_byte_budget=65536, lock_timeout_ms=50)
            except sqlite3.OperationalError as error:
                if error.sqlite_errorcode != sqlite3.SQLITE_BUSY:
                    raise
                elapsed = perf_counter_ns() - start
            else:
                raise AssertionError("Expected SQLITE_BUSY while the other writer held its transaction")
            assert observed_state(state, reports) == before
            holder.rollback()

        pages = []
        index = int(warm)
        while index < len(reports):
            page = resume(inventory, pin, state, 16, snapshot=snapshot,
                          report_byte_budget=1024, lock_timeout_ms=50)
            end = page["examined"]
            assert index < end <= len(reports)
            assert page["next_byte"] == offsets[end]
            assert page["batch"]["retired"] == page["batch"]["examined"] == end - index
            used = sum(sizes[index:end])
            assert page["admitted_report_bytes"] == used
            assert used <= 1024 or end == index + 1
            assert page["complete"] == (end == len(reports))
            pages.append(page)
            index = end
        assert pages[0]["batch"]["examined"] == 1 and pages[0]["admitted_report_bytes"] > 1024
        eof = resume(inventory, pin, state, 16, snapshot=snapshot, report_byte_budget=1024)
        assert eof["complete"] and eof["next_byte"] == offsets[-1] and eof["batch"]["examined"] == 0
        assert eof["examined"] == len(reports) and eof["admitted_report_bytes"] == 0
        for path, route, digest in reports:
            verify(path.read_bytes(), route, digest)
            assert scoped_directory(path, RESTORE_SCOPE, route.digest) is None
        return dict(snapshot=snapshot, warm=warm, inventory_pin=pin, report_sizes=sizes,
                    offsets=offsets, timeout_ms=50, failed_budget=65536, retry_budget=1024,
                    busy_call_ns=elapsed, unchanged_after_busy=True, receipts=pages,
                    eof=eof, verified_outputs=len(reports))


if __name__ == "__main__":
    print(json.dumps([trial(snapshot, warm) for _ in range(3) for snapshot in (False, True)
                      for warm in (False, True)], indent=2))
