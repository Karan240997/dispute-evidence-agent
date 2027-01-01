"""Run one restartable offline maintenance batch on a pinned JSONL inventory."""
import argparse
from contextlib import closing
from hashlib import sha256
from io import BytesIO
import json
import os
from pathlib import Path
import sqlite3
import stat

from restore_maintenance import assignments, retire_batch


def absolute_assignments(lines):
    for route, destination, digest in assignments(lines):
        if not route.root.is_absolute() or not destination.is_absolute():
            raise ValueError("A persistent inventory requires absolute assignment paths.")
        yield route, destination, digest


def source_identity(info):
    return json.dumps([info.st_dev, info.st_ino, info.st_size, info.st_mtime_ns, info.st_ctime_ns])


def retire_page(lines, offset, limit, byte_budget):
    """Commit the inventory offset only for assignments actually admitted."""
    after = offset
    admitted_bytes = 0

    def admitted():
        nonlocal after, admitted_bytes
        for line in lines:
            assignment, = absolute_assignments((line,))
            if byte_budget is not None:
                try:
                    info = assignment[1].lstat()
                    size = info.st_size if stat.S_ISREG(info.st_mode) else 0
                except FileNotFoundError:
                    size = 0
                if after != offset and admitted_bytes + size > byte_budget:
                    break
                admitted_bytes += size
            after += len(line)
            yield assignment
            if byte_budget is not None and admitted_bytes > byte_budget:
                break

    counts = retire_batch(admitted(), limit)
    return counts, after, admitted_bytes


def read_snapshot_page(db, inventory, pin, offset, limit, byte_budget=None):
    db.execute("CREATE TABLE IF NOT EXISTS inventory_source "
               "(id INTEGER PRIMARY KEY CHECK(id=1), identity TEXT NOT NULL)")
    db.execute("CREATE TABLE IF NOT EXISTS inventory_line "
               "(start INTEGER PRIMARY KEY, line BLOB NOT NULL)")
    info = inventory.stat()
    identity = source_identity(info)
    saved = db.execute("SELECT identity FROM inventory_source WHERE id=1").fetchone()
    if saved is None:
        digest = sha256()

        def records(source):
            start = 0
            for line in source:
                digest.update(line)
                yield start, line
                start += len(line)

        with inventory.open("rb") as source:
            if source_identity(os.fstat(source.fileno())) != identity:
                raise ValueError("Inventory changed before import.")
            db.executemany("INSERT INTO inventory_line VALUES(?,?)", records(source))
        if digest.hexdigest() != pin:
            raise ValueError("Inventory bytes differ from expected pin.")
        db.execute("INSERT INTO inventory_source VALUES(1,?)", (identity,))
    elif saved[0] != identity:
        raise ValueError("Inventory changed since snapshot import.")
    if source_identity(inventory.stat()) != identity:
        raise ValueError("Inventory changed during snapshot lookup.")

    rows = db.execute("SELECT line FROM inventory_line WHERE start>=? ORDER BY start LIMIT ?",
                      (offset, min(limit, 2**63 - 1)))
    counts, after, used = retire_page((row[0] for row in rows), offset, limit, byte_budget)
    return counts, after, info.st_size, used


DEFAULT_LOCK_TIMEOUT_MS = 30_000


def resume(inventory, pin, state, limit, *, snapshot=False, report_byte_budget=None,
           lock_timeout_ms=DEFAULT_LOCK_TIMEOUT_MS):
    if type(lock_timeout_ms) is not int or not 0 <= lock_timeout_ms <= 2**31 - 1:
        raise ValueError("Lock timeout must be an integer from 0 to 2147483647 milliseconds.")
    if type(limit) is not int or limit <= 0:
        raise ValueError("Limit must be a positive integer.")
    if report_byte_budget is not None and (type(report_byte_budget) is not int or report_byte_budget <= 0):
        raise ValueError("Report byte budget must be a positive integer.")
    if not snapshot:
        content = inventory.read_bytes()
        if sha256(content).hexdigest() != pin:
            raise ValueError("Inventory bytes differ from expected pin.")
    with closing(sqlite3.connect(state, timeout=lock_timeout_ms / 1000)) as db:
        with db:
            db.execute("BEGIN IMMEDIATE")
            db.execute("CREATE TABLE IF NOT EXISTS cursor (id INTEGER PRIMARY KEY CHECK(id=1), "
                       "pin TEXT NOT NULL, offset INTEGER NOT NULL, examined INTEGER NOT NULL)")
            db.execute("INSERT OR IGNORE INTO cursor VALUES(1,?,0,0)", (pin,))
            saved, offset, examined = db.execute("SELECT pin, offset, examined FROM cursor WHERE id=1").fetchone()
            if saved != pin:
                raise ValueError("Cursor belongs to another inventory.")
            if snapshot:
                counts, after, size, used = read_snapshot_page(db, inventory, pin, offset, limit, report_byte_budget)
            else:
                lines = BytesIO(content)
                lines.seek(offset)
                counts, after, used = retire_page(lines, offset, limit, report_byte_budget)
                size = len(content)
            examined += counts["examined"]
            db.execute("UPDATE cursor SET offset=?, examined=? WHERE id=1", (after, examined))
    receipt = dict(batch=counts, examined=examined, next_byte=after, complete=after == size)
    if report_byte_budget is not None:
        receipt["admitted_report_bytes"] = used
    return receipt


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("inventory", type=Path)
    parser.add_argument("pin")
    parser.add_argument("state", type=Path)
    parser.add_argument("--limit", type=int, default=32)
    parser.add_argument("--snapshot", action="store_true",
                        help="Import pinned rows once into the trusted local cursor database.")
    parser.add_argument("--report-byte-budget", type=int,
                        help="Admit this many report bytes per call, or one larger report alone.")
    parser.add_argument("--lock-timeout-ms", type=int, default=DEFAULT_LOCK_TIMEOUT_MS,
                        help="SQLite lock wait in milliseconds (default 30000, 0 returns immediately).")
    args = parser.parse_args()
    try:
        receipt = resume(args.inventory, args.pin, args.state, args.limit, snapshot=args.snapshot,
                         report_byte_budget=args.report_byte_budget, lock_timeout_ms=args.lock_timeout_ms)
    except sqlite3.OperationalError as error:
        if getattr(error, "sqlite_errorcode", None) != sqlite3.SQLITE_BUSY:
            raise
        parser.exit(1, "Cursor database is busy. Retry with the same inventory and state file.\n")
    except ValueError as error:
        parser.error(str(error))
    print(json.dumps(receipt))
