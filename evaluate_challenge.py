"""Independent synthetic review scenarios for the durable-handoff release."""
import json

from evidence import Store, run
from evaluate import assess


def challenge():
    # Independently authored case/gold pairs; the evidence graph never sees the answers.
    specifications = [
        ("anniversary", "2024-12-31", "shipping_receipt", "none", "delivery-2024v1"),
        ("retry", "2025-01-01", "delivery_scan", "delay", "delivery-2025v2"),
        ("alias", "2025-01-01", None, "none", None),
        ("conflict", "2025-01-01", "delivery_scan", "none", None),
        ("outage", "2025-01-02", "delivery_scan", "unavailable", None),
    ]
    outcomes = []
    supported = abstentions = valid = emitted = 0
    for name, filing, document, fault, policy in specifications:
        cid = "challenge-" + name
        def row(tag, kind, **extra):
            return {"id": cid + ":" + tag, "case_id": cid, "kind": kind,
                    "available": filing, "text": "Synthetic review fixture", **extra}
        records = [row("filing", "filing"),
                   row("capture", "captured", payment_id=cid, amount_minor=7961, currency="USD")]
        if document:
            records.append(row("document", document))
        if name == "alias":
            # Similar case, same customer alias, wrong evidence owner.
            records.append(row("document", "delivery_scan", case_id="challenge-retry"))
        if name == "conflict":
            records.append(row("revision", "captured", payment_id=cid, amount_minor=7956, currency="USD"))
        case = {"id": cid, "alias": "Echo shared", "as_of": "2025-01-10", "payment_id": cid,
                "filing": filing, "family": "delivery", "records": records}
        gold = {"answer": None if not policy else {
            "policy_id": policy, "amount_minor": 7961, "currency": "USD",
            "evidence_ids": [cid + ":" + tag for tag in ("filing", "capture", "document")]}}
        result = run(Store([case]), cid, fault=fault)
        full, abstain, correct, claims = assess(case, gold, result)
        outcomes.append({"scenario": name, "case": cid, "fault": fault,
                         "expected": "draft" if policy else "abstain", "draft": result["draft"]})
        supported += full
        abstentions += abstain
        valid += correct
        emitted += claims
    return {"answerable": 2, "fully_supported": supported, "must_abstain": 3,
            "correct_abstentions": abstentions, "valid_claim_citations": valid,
            "emitted_claim_citations": emitted, "outcomes": outcomes}


if __name__ == "__main__":
    score = challenge()
    print(json.dumps(score, indent=2))
    assert (score["fully_supported"], score["correct_abstentions"], score["valid_claim_citations"],
            score["emitted_claim_citations"]) == (2, 3, 6, 6)
