"""Analyst decisions on immutable observations of two local report versions."""
from contextlib import closing
from dataclasses import dataclass
from hashlib import sha256
import sqlite3


@dataclass(frozen=True)
class ReportPair:
    late: str
    active: str


def observe(route):
    if route.selected() != "v2":
        raise ValueError("Activate version 2 before reconciling a late report.")
    contents = []
    for version in ("v1", "v2"):
        content = route.path(version).read_bytes()
        route.parse(content)
        contents.append(content)
    return ReportPair(*(sha256(item).hexdigest() for item in contents)), contents[0]


def preview(route):
    pair, _ = observe(route)
    return pair


def _record(route, expected, analyst, decision, *, archive):
    if not isinstance(analyst, str) or not analyst.strip():
        raise ValueError("Name the responsible analyst.")
    if decision not in ("retain", "archive-copy"):
        raise ValueError("Unknown analyst decision.")
    with closing(sqlite3.connect(route.root / ".late-reviews.sqlite3", timeout=10)) as db, db:
        db.execute("BEGIN IMMEDIATE")
        pair, late = observe(route)
        if pair != expected:
            raise ValueError("The report digests changed. Review the current pair.")
        db.execute("""CREATE TABLE IF NOT EXISTS reviews (
            scope TEXT NOT NULL, late TEXT NOT NULL, active TEXT NOT NULL,
            analyst TEXT NOT NULL, decision TEXT NOT NULL, archived BLOB,
            PRIMARY KEY (scope, late, active))""")
        key = (route.digest, pair.late, pair.active)
        row = db.execute("""SELECT analyst, decision, archived IS NOT NULL FROM reviews
                            WHERE scope=? AND late=? AND active=?""", key).fetchone()
        if row is None:
            if archive:
                raise ValueError("The analyst must acknowledge the pair first.")
            db.execute("INSERT INTO reviews VALUES (?, ?, ?, ?, ?, NULL)", (*key, analyst, decision))
            return "acknowledged"
        if row[:2] != (analyst, decision):
            raise ValueError("A different acknowledgment already binds these reports.")
        if not archive:
            return "already-acknowledged"
        if row[2]:
            return "already-archived"
        db.execute("UPDATE reviews SET archived=? WHERE scope=? AND late=? AND active=?", (late, *key))
        return "archived"


def acknowledge(route, expected, analyst, decision):
    return _record(route, expected, analyst, decision, archive=False)


def archive_copy(route, expected, analyst):
    return _record(route, expected, analyst, "archive-copy", archive=True)
