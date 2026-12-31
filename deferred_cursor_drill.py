"""Interrupt a budget-limited page while two other processes enter the same cursor."""
from itertools import accumulate
import json
from multiprocessing import get_context
import os
from pathlib import Path
import signal
import sqlite3
from tempfile import TemporaryDirectory
from time import perf_counter_ns
from unittest.mock import patch

from archive_restore import verify
from maintenance_cursor import resume, retire_page
from maintenance_cursor_drill import prepare_counts


def holder(args, snapshot, budget, phase, paused, release):
    def pause_page(*values):
        result = retire_page(*values)
        assert result[0]["retired"] == 2 and result[2] == budget
        paused.set()
        if not release.wait(30):
            raise TimeoutError("Contenders did not enter the write path")
        if phase == "before":
            os.kill(os.getpid(), signal.SIGKILL)
        return result

    class KillAfterCommit(sqlite3.Connection):
        def __exit__(self, *exc):
            result = super().__exit__(*exc)
            if exc[0] is None and phase == "after":
                os.kill(os.getpid(), signal.SIGKILL)
            return result

    connect = sqlite3.connect
    with patch("maintenance_cursor.retire_page", pause_page), patch(
        "maintenance_cursor.sqlite3.connect",
        lambda *a, **kw: connect(*a, factory=KillAfterCommit, **kw),
    ):
        resume(*args, snapshot=snapshot, report_byte_budget=budget)


def contender(args, snapshot, budget, entered, output):
    class TracedConnection(sqlite3.Connection):
        def execute(self, sql, *values):
            if sql == "BEGIN IMMEDIATE":
                entered.set()
            return super().execute(sql, *values)

    connect = sqlite3.connect
    pages = []
    with patch("maintenance_cursor.sqlite3.connect",
               lambda *a, **kw: connect(*a, factory=TracedConnection, **kw)):
        while True:
            page = resume(*args, snapshot=snapshot, report_byte_budget=budget)
            pages.append(page)
            if page["complete"]:
                break
    output.write_text(json.dumps(pages))


def trial(snapshot, phase):
    if phase not in ("before", "after"):
        raise ValueError("Unknown commit boundary")
    ctx = get_context("spawn")
    budgets = (1024, 65536)
    with TemporaryDirectory() as tmp:
        root = Path(tmp)
        source, pin, reports = prepare_counts(root, [8, 8, 2048, 8] * 3)
        sizes = [path.stat().st_size for path, _, _ in reports]
        offsets = list(accumulate(map(len, source.read_bytes().splitlines(keepends=True))))
        args = (source, pin, root / "cursor.db", 16)
        paused, release = ctx.Event(), ctx.Event()
        first = ctx.Process(target=holder, args=(args, snapshot, sum(sizes[:2]), phase, paused, release))
        processes = [first]
        entries = [ctx.Event() for _ in budgets]
        files = [root / f"pages-{budget}.json" for budget in budgets]
        first.start()
        try:
            if not paused.wait(30):
                raise TimeoutError("Holder did not defer the third assignment")
            for budget, entered, output in zip(budgets, entries, files):
                other = ctx.Process(target=contender, args=(args, snapshot, budget, entered, output))
                other.start()
                processes.append(other)
            if not all(event.wait(30) for event in entries):
                raise TimeoutError("A contender did not enter BEGIN IMMEDIATE")
            start = perf_counter_ns()
            release.set()
            for process in processes:
                process.join(30)
            if [p.exitcode for p in processes] != [-signal.SIGKILL, 0, 0]:
                raise RuntimeError("Unexpected child exit status")
            elapsed = perf_counter_ns() - start
        finally:
            for process in processes:
                if process.is_alive():
                    process.kill()
                process.join()

        by_worker = [json.loads(path.read_text()) for path in files]
        pages = sorted(((page["examined"], budget, page) for budget, group in zip(budgets, by_worker)
                        for page in group if page["batch"]["examined"]), key=lambda row: row[0])
        previous = 0 if phase == "before" else 2
        absent = retired = 0
        for end, budget, page in pages:
            count = page["batch"]["examined"]
            assert previous + count == end and page["next_byte"] == offsets[end-1]
            used = sum(sizes[previous:end])
            assert used == page["admitted_report_bytes"] and (used <= budget or count == 1)
            absent += page["batch"]["absent"]
            retired += page["batch"]["retired"]
            previous = end
        assert previous == len(reports) and retired == 10 and absent == (2 if phase == "before" else 0)
        assert all(group[-1]["complete"] and group[-1]["next_byte"] == offsets[-1] for group in by_worker)
        for path, route, digest in reports:
            verify(path.read_bytes(), route, digest)
        return dict(snapshot=snapshot, kill=phase, inventory_pin=pin, verified=len(reports),
                    budgets=budgets, resumed_retired=retired, repeated_absent=absent,
                    release_to_join_ns=elapsed, worker_receipts=by_worker)


if __name__ == "__main__":
    print(json.dumps([trial(mode, phase) for _ in range(3) for mode in (False, True)
                      for phase in ("before", "after")], indent=2))
