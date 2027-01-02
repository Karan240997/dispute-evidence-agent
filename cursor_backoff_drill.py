"""Replay an independent writer's progress between a busy attempt and its retry."""
from contextlib import closing
from itertools import accumulate
import json
from pathlib import Path
import sqlite3
import subprocess
import sys
from tempfile import TemporaryDirectory
from time import perf_counter_ns

from archive_restore import verify
from cursor_lock_retry_drill import observed_state
from maintenance_cursor import resume
from maintenance_cursor_drill import prepare_counts


def trial(snapshot, finish):
    with TemporaryDirectory() as tmp:
        root = Path(tmp)
        inventory, pin, reports = prepare_counts(root, [8, 8, 2048, 8, 8])
        state = root / "state.db"
        args = (inventory, pin, state)
        offsets = [0, *accumulate(map(len, inventory.read_bytes().splitlines(keepends=True)))]
        sizes = [path.stat().st_size for path, _, _ in reports]
        prefix = resume(*args, 1, snapshot=snapshot, report_byte_budget=65536)
        with closing(sqlite3.connect(state)) as holder:
            holder.execute("BEGIN IMMEDIATE")
            before = observed_state(state, reports)
            try:
                resume(*args, 16, snapshot=snapshot, report_byte_budget=65536, lock_timeout_ms=10)
            except sqlite3.OperationalError as error:
                if error.sqlite_errorcode != sqlite3.SQLITE_BUSY:
                    raise
            else:
                raise AssertionError("Missing busy response")
            assert observed_state(state, reports) == before
            holder.rollback()

        command = [sys.executable, str(Path(__file__).with_name("maintenance_cursor.py")),
                   str(inventory), pin, str(state), "--limit", "16" if finish else "1",
                   "--report-byte-budget", "65536"]
        if snapshot:
            command.append("--snapshot")
        other = json.loads(subprocess.check_output(command, text=True, timeout=30))
        assert other["examined"] == (5 if finish else 2)
        retries = []
        started = perf_counter_ns()
        for _ in range(len(reports)):
            receipt = resume(*args, 16, snapshot=snapshot, report_byte_budget=1024)
            retries.append(receipt)
            if receipt["complete"]:
                break
        elapsed = perf_counter_ns() - started
        assert retries[-1]["complete"] and retries[-1]["examined"] == len(reports)
        assert retries[0]["batch"]["examined"] == (0 if finish else 1)
        if not finish:
            assert retries[0]["admitted_report_bytes"] == sizes[2] > 1024
        index = 0
        for page in [prefix, other, *retries]:
            end = page["examined"]
            batch = page["batch"]
            assert batch["retired"] == batch["examined"] == end - index
            assert batch["absent"] == 0 and page["next_byte"] == offsets[end]
            assert page["admitted_report_bytes"] == sum(sizes[index:end])
            index = end
        assert not any(observed_state(state, reports)[1])
        for path, route, digest in reports:
            verify(path.read_bytes(), route, digest)
        return dict(snapshot=snapshot, intervening_writer_finished=finish, pin=pin,
                    inventory_offsets=offsets, report_bytes=sizes, prefix=prefix,
                    intervening=other, retries=retries, retry_sequence_ns=elapsed,
                    verified_outputs=len(reports))


if __name__ == "__main__":
    print(json.dumps([trial(mode, finish) for _ in range(3) for mode in (False, True)
                      for finish in (False, True)], indent=2))
