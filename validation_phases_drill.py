"""Measure the in-memory application checks for a restored synthetic report."""
from dataclasses import replace
from hashlib import sha256
import json
from pathlib import Path
from tempfile import TemporaryDirectory
from time import perf_counter_ns

from archive_restore import verify, verify_digest
from maintenance_cursor_drill import prepare


def staged(content, route, pin):
    verify_digest(content, pin)
    return route.validate(route.decode(content))


def rejection_controls(content, route, pin):
    duplicate = b'{"tenant":"fixture",' + content.lstrip()[1:]
    record = route.parse(content)
    invalid_count = json.dumps(dict(record, added_count=-1)).encode()
    controls = [
        ("pin", content, route, "invalid"),
        ("duplicate", duplicate, route, sha256(duplicate).hexdigest()),
        ("case", content, replace(route, case=route.case + "-other"), pin),
        ("count", invalid_count, route, sha256(invalid_count).hexdigest()),
    ]
    results = {}
    for name, data, target, expected in controls:
        failures = []
        for check in (verify, staged):
            try:
                check(data, target, expected)
            except ValueError as exc:
                failures.append((type(exc).__name__, str(exc)))
        assert len(failures) == 2 and failures[0] == failures[1]
        results[name] = failures[0]
    return results


def time_pass(rows, mode):
    digest_ns = decode_ns = validate_ns = 0
    begin = perf_counter_ns()
    for content, route, pin in rows:
        if mode == "plain":
            verify(content, route, pin)
            continue
        start = perf_counter_ns()
        verify_digest(content, pin)
        checked = perf_counter_ns()
        report = route.decode(content)
        decoded = perf_counter_ns()
        route.validate(report)
        end = perf_counter_ns()
        digest_ns += checked - start
        decode_ns += decoded - checked
        validate_ns += end - decoded
        del report
    result = dict(elapsed_ns=perf_counter_ns() - begin, visits=len(rows))
    if mode == "staged":
        result["stage_ns"] = dict(digest=digest_ns, decode=decode_ns, validate=validate_ns)
    return result


def experiment(changed_ids, size=128):
    with TemporaryDirectory() as tmp:
        _, inventory_pin, reports = prepare(Path(tmp), size, changed_ids=changed_ids)
        rows = [(dest.read_bytes(), route, pin) for dest, route, pin in reports]
        for content, route, pin in rows:
            verify(content, route, pin)
            assert staged(content, route, pin) == route.parse(content)
        controls = rejection_controls(*rows[0])
        pairs = []
        for order in (("plain", "staged"), ("staged", "plain")) * 2:
            pairs.append(dict(order=order, arms={mode: time_pass(rows, mode) for mode in order}))
        return dict(changed_ids=changed_ids, reports=size, output_bytes=sum(len(row[0]) for row in rows),
                    inventory_pin=inventory_pin, controls=controls, pairs=pairs)


if __name__ == "__main__":
    print(json.dumps([experiment(count) for count in (8, 2048)], indent=2))
