"""Score the frozen, synthetic 32-case decision challenge without exposing labels to inference."""
import argparse
from collections import Counter, defaultdict
from hashlib import sha256
import json
import os
from pathlib import Path
from uuid import uuid4

import psycopg

from evidence import Store, run
from handoff import ReviewDesk, initialize

FIXTURE = Path(__file__).resolve().parent / "data" / "decision_challenge.json"
FROZEN_SHA256 = "a3a6a3506047a45ee87fe7abd428c4473ae21686d19d9f0852f4bd1136558e01"
TYPES = ("effective_policy", "settled_capture", "required_document")


def compare(draft, label):
    claims = draft["claims"]
    captures = [ref for claim in claims for ref in claim["cite"]]
    counts = Counter(cases=1, drafts=int(draft["status"] == "draft"), emitted_citations=len(captures))
    if "abstain" in label:
        counts["must_abstain"] = 1
        counts["correct_abstentions"] = int(draft["status"] == "abstain" and not claims
                                            and draft["reason"] == label["abstain"])
        return counts, bool(counts["correct_abstentions"])

    counts["answerable"] = 1
    values = (label["policy"], [label["amount_minor"], label["currency"]], label["required"])
    expected = dict(zip(TYPES, zip(values, label["citations"])))
    for claim in claims:
        value_and_source = expected.get(claim["type"])
        if (claim["policy_id"] == label["policy"] and value_and_source is not None
                and (claim["value"], claim["cite"]) == (value_and_source[0], [value_and_source[1]])):
            counts["valid_citations"] += 1
    all_types = Counter(claim["type"] for claim in claims) == Counter(TYPES)
    supported = draft["status"] == "draft" and all_types and counts["valid_citations"] == 3
    counts["fully_supported"] = int(supported)
    return counts, bool(supported)


def summarize(counts):
    return {
        "coverage_drafts_over_cases": [counts["drafts"], counts["cases"]],
        "fully_supported_over_answerable": [counts["fully_supported"], counts["answerable"]],
        "correct_abstentions_over_required": [counts["correct_abstentions"], counts["must_abstain"]],
        "valid_over_emitted_claim_citations": [counts["valid_citations"], counts["emitted_citations"]],
    }


def tenant_drill(dsn, scenarios, expected_drafts):
    """Check colliding external IDs using the production code path on a disposable PostgreSQL DB."""
    initialize(dsn)
    prefix = "challenge-" + uuid4().hex
    grouped = defaultdict(list)
    for s in scenarios:
        grouped[s["case"]["id"]].append(s)
    passed = 0
    try:
        for cid, pair in sorted(grouped.items()):
            if len(pair) != 2 or pair[0]["tenant"] == pair[1]["tenant"]:
                raise ValueError("Expected two distinct tenant scopes with the same case ID")
            first, other = [ReviewDesk(dsn, prefix + "-" + s["tenant"], [cid], Store([s["case"]]))
                            for s in pair]
            revision = "same-revision"
            if not first.propose(cid, revision) or other.saved(cid, revision) is not None:
                raise AssertionError(f"Tenant isolation failed before second insert for {cid}")
            if not other.propose(cid, revision):
                raise AssertionError(f"Cross-tenant key incorrectly suppressed the second insert for {cid}")
            for subject, desk in zip(pair, (first, other)):
                owner_draft = desk.saved(cid, revision)["draft"]
                if owner_draft != expected_drafts[subject["scenario"]]:
                    raise AssertionError(f"Receipt belongs to the wrong tenant for {cid}")
            passed += 1
    finally:
        with psycopg.connect(dsn) as conn:
            for tenant in {s["tenant"] for s in scenarios}:
                conn.execute("DELETE FROM analyst_review_proposals WHERE tenant_id=%s", (prefix + "-" + tenant,))
    return {"pairs_passed": passed, "pairs_attempted": len(grouped),
            "tenant_scoped_saved_drafts_checked": passed * 2}


def evaluate(dsn=None):
    fixture = FIXTURE.read_bytes()
    actual_hash = sha256(fixture).hexdigest()
    if actual_hash != FROZEN_SHA256:
        raise ValueError("Frozen inputs or labels changed")
    dataset = json.loads(fixture)
    inputs, labels = dataset["inputs"], dataset["gold"]
    keys = [s["scenario"] for s in inputs]
    if len(keys) != len(set(keys)) or set(keys) != labels.keys():
        raise ValueError("Scenario keys do not match the gold labels")
    totals, per_category = Counter(), defaultdict(Counter)
    focal = {}
    results = []
    for s in inputs:
        case = s["case"]
        name = s["scenario"]
        draft = run(Store([case]), case["id"], fault=s["fault"])["draft"]
        focal[name] = draft
        counts, correct = compare(draft, labels[name])
        per_category[s["category"]].update(counts)
        totals.update(counts)
        row = {"scenario": name, "category": s["category"], "passed": correct, "observed": draft}
        if "prior" in s:
            prior = s["prior"]
            row["prior_snapshot_draft"] = run(Store([prior]), prior["id"])["draft"]
        results.append(row)
    collisions = [s for s in inputs if s["category"] == "tenant_collisions"]
    return {
        "fixture_sha256": actual_hash, "by_category": {k: summarize(v) for k, v in per_category.items()},
        "total": summarize(totals), "postgresql": tenant_drill(dsn, collisions, focal) if dsn else None,
        "failed_cases": [row["scenario"] for row in results if not row["passed"]], "outcomes": results,
    }


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--postgres", action="store_true", help="require the durable tenant-collision probes")
    args = parser.parse_args()
    dsn = os.getenv("REVIEW_DATABASE_URL") if args.postgres else None
    if args.postgres and not dsn:
        parser.error("--postgres requires REVIEW_DATABASE_URL for a disposable database")
    report = evaluate(dsn)
    print(json.dumps(report, indent=2))
    raise SystemExit(bool(report["failed_cases"]))
