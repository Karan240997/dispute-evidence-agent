"""Run one restartable offline maintenance batch on a pinned JSONL inventory."""
import argparse
from contextlib import closing
from hashlib import sha256
from io import BytesIO
import json
from pathlib import Path
import sqlite3

from restore_maintenance import assignments, retire_batch


def absolute_assignments(lines):
    for route, destination, digest in assignments(lines):
        if not route.root.is_absolute() or not destination.is_absolute():
            raise ValueError("A persistent inventory requires absolute assignment paths.")
        yield route, destination, digest


def resume(inventory, pin, state, limit):
    if type(limit) is not int or limit <= 0:
        raise ValueError("Limit must be a positive integer.")
    content = inventory.read_bytes()
    if sha256(content).hexdigest() != pin:
        raise ValueError("Inventory bytes differ from expected pin.")
    lines = BytesIO(content)
    with closing(sqlite3.connect(state, timeout=30)) as db:
        with db:
            db.execute("CREATE TABLE IF NOT EXISTS cursor (id INTEGER PRIMARY KEY CHECK(id=1), "
                       "pin TEXT NOT NULL, offset INTEGER NOT NULL, examined INTEGER NOT NULL)")
            db.execute("INSERT OR IGNORE INTO cursor VALUES(1,?,0,0)", (pin,))
        with db:
            db.execute("BEGIN IMMEDIATE")
            saved, offset, examined = db.execute("SELECT pin, offset, examined FROM cursor WHERE id=1").fetchone()
            if saved != pin:
                raise ValueError("Cursor belongs to another inventory.")
            lines.seek(offset)
            counts = retire_batch(absolute_assignments(lines), limit)
            after = lines.tell()
            examined += counts["examined"]
            db.execute("UPDATE cursor SET offset=?, examined=? WHERE id=1", (after, examined))
    return dict(batch=counts, examined=examined, next_byte=after, complete=after == len(content))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("inventory", type=Path)
    parser.add_argument("pin")
    parser.add_argument("state", type=Path)
    parser.add_argument("--limit", type=int, default=32)
    args = parser.parse_args()
    print(json.dumps(resume(args.inventory, args.pin, args.state, args.limit)))
