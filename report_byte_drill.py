"""Compare report-byte and count-only cursor pages on a clustered inventory."""
from functools import partial
import json
from pathlib import Path
from tempfile import TemporaryDirectory

from full_sweep_drill import sweep
from maintenance_cursor import resume
from maintenance_cursor_drill import prepare_counts


def experiment():
    budget = 64 * 1024
    with TemporaryDirectory() as tmp:
        root = Path(tmp)
        source, pin, reports = prepare_counts(root, [8] * 32 + [2048] * 32 + [16384])
        sizes = [path.stat().st_size for path, _, _ in reports]
        trials = []
        for indexed in (False, True):
            for pair, order in enumerate((("count", "bytes"), ("bytes", "count"))):
                for arm in order:
                    cap = budget if arm == "bytes" else None
                    receipts, timing = sweep(source, pin, root / f"{indexed}-{pair}-{arm}.db",
                                             reports, indexed, 16,
                                             run_page=partial(resume, report_byte_budget=cap))
                    pages = []
                    start = 0
                    for receipt in receipts:
                        end = receipt["examined"]
                        used = sum(sizes[start:end])
                        if cap is not None:
                            assert receipt["admitted_report_bytes"] == used
                            assert used <= cap or end - start == 1
                        pages.append(dict(count=end-start, report_bytes=used,
                                          next_byte=receipt["next_byte"]))
                        start = end
                    assert start == len(reports) and pages[-1]["next_byte"] == source.stat().st_size
                    trials.append(dict(snapshot=indexed, pair=pair, arm=arm,
                                       pages=pages, timing=timing))
        return dict(byte_budget=budget, inventory_pin=pin, report_sizes=sizes, trials=trials)


if __name__ == "__main__":
    print(json.dumps(experiment(), indent=2))
