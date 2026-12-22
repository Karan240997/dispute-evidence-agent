"""Run one restartable offline maintenance batch on a pinned JSONL inventory."""
import argparse
from contextlib import closing
from hashlib import sha256
from io import BytesIO
import json
import os
from pathlib import Path
import sqlite3

from restore_maintenance import assignments, retire_batch


def absolute_assignments(lines):
    for route, destination, digest in assignments(lines):
        if not route.root.is_absolute() or not destination.is_absolute():
            raise ValueError("A persistent inventory requires absolute assignment paths.")
        yield route, destination, digest


def source_identity(info):
    return json.dumps([info.st_dev, info.st_ino, info.st_size, info.st_mtime_ns, info.st_ctime_ns])


def read_snapshot_page(db, inventory, pin, offset, limit):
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
    after = offset

    def selected_lines():
        nonlocal after
        for (line,) in rows:
            after += len(line)
            yield line

    counts = retire_batch(absolute_assignments(selected_lines()), limit)
    return counts, after, info.st_size


def resume(inventory, pin, state, limit, *, snapshot=False):
    if type(limit) is not int or limit <= 0:
        raise ValueError("Limit must be a positive integer.")
    if not snapshot:
        content = inventory.read_bytes()
        if sha256(content).hexdigest() != pin:
            raise ValueError("Inventory bytes differ from expected pin.")
    with closing(sqlite3.connect(state, timeout=30)) as db:
        with db:
            db.execute("BEGIN IMMEDIATE")
            db.execute("CREATE TABLE IF NOT EXISTS cursor (id INTEGER PRIMARY KEY CHECK(id=1), "
                       "pin TEXT NOT NULL, offset INTEGER NOT NULL, examined INTEGER NOT NULL)")
            db.execute("INSERT OR IGNORE INTO cursor VALUES(1,?,0,0)", (pin,))
            saved, offset, examined = db.execute("SELECT pin, offset, examined FROM cursor WHERE id=1").fetchone()
            if saved != pin:
                raise ValueError("Cursor belongs to another inventory.")
            if snapshot:
                counts, after, size = read_snapshot_page(db, inventory, pin, offset, limit)
            else:
                lines = BytesIO(content)
                lines.seek(offset)
                counts = retire_batch(absolute_assignments(lines), limit)
                after, size = lines.tell(), len(content)
            examined += counts["examined"]
            db.execute("UPDATE cursor SET offset=?, examined=? WHERE id=1", (after, examined))
    return dict(batch=counts, examined=examined, next_byte=after, complete=after == size)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("inventory", type=Path)
    parser.add_argument("pin")
    parser.add_argument("state", type=Path)
    parser.add_argument("--limit", type=int, default=32)
    parser.add_argument("--snapshot", action="store_true",
                        help="Import pinned rows once into the trusted local cursor database.")
    args = parser.parse_args()
    print(json.dumps(resume(args.inventory, args.pin, args.state, args.limit, snapshot=args.snapshot)))
