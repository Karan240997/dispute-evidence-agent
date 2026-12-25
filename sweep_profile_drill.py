"""Measure which parts of a verified sweep account for its runtime."""
import cProfile
from functools import partial
import json
from pathlib import Path
import pstats
from tempfile import TemporaryDirectory

from archive_restore import verify
from full_sweep_drill import sweep
from maintenance_cursor import resume
from maintenance_cursor_drill import prepare
from restore_maintenance import retire_verified
from suspension_stages import retire_empty


def stats_key(function):
    code = function.__code__
    return code.co_filename, code.co_firstlineno, code.co_name


def breakdown(profile, assignments):
    stats = pstats.Stats(profile).stats
    scope = stats_key(retire_verified)
    total = stats[stats_key(resume)][3]
    retirement = stats[scope][3]
    times = {}
    for label, function in (("read", Path.read_bytes), ("validate", verify),
                            ("retire_directory", retire_empty)):
        key = stats_key(function)
        calls, _, _, seconds = stats[key][4][scope]
        if calls != assignments:
            raise AssertionError(f"{label} counted {calls} calls for {assignments} assignments")
        times[label] = seconds
    times["other_assignment"] = retirement - sum(times.values())
    times["cursor_and_inventory"] = total - retirement
    return {label: round(seconds * 1000, 5) for label, seconds in times.items()}


def measure(changed_ids, size=128, batch=16):
    with TemporaryDirectory() as tmp:
        root = Path(tmp)
        source, pin, reports = prepare(root, size, changed_ids=changed_ids)
        reference = None
        pairs = []
        for mode in ("full", "snapshot"):
            for order in (("plain", "profile"), ("profile", "plain")):
                arms = {}
                for label in order:
                    state = root / f"{mode}-{order[0]}-{label}.sqlite"
                    profile = cProfile.Profile()
                    runner = partial(profile.runcall, resume) if label == "profile" else resume
                    receipts, arm = sweep(source, pin, state, reports, mode == "snapshot",
                                          batch, run_page=runner)
                    if reference is None:
                        reference = receipts
                    assert receipts == reference
                    if label == "profile":
                        arm["stages_ms"] = breakdown(profile, size)
                    arms[label] = arm
                pairs.append(dict(mode=mode, order=order, arms=arms, profile_over_plain=
                                  arms["profile"]["total_ns"] / arms["plain"]["total_ns"]))
        return dict(changed_ids=changed_ids, assignments=size, batch=batch, pin=pin,
                    inventory_bytes=source.stat().st_size,
                    output_bytes=sum(dest.stat().st_size for dest, _, _ in reports), pairs=pairs)


if __name__ == "__main__":
    print(json.dumps([measure(count) for count in (8, 2048)], indent=2))
