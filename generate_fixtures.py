"""Regenerate committed, synthetic evaluation fixtures. No code imports the gold at runtime."""
import json
from pathlib import Path

HERE = Path(__file__).resolve().parent / "data"
POLICIES = [
    {"id":f"{family}-{version}","family":family,"effective":start,"end":end,
     "available":pub,"required":req,"title":title,
     "text":f"{family} dispute evidence requirements: verify {req.replace('_',' ')} and a settled capture before preparing a review draft. No automatic disposition."}
    for family, version, start, end, pub, req, title in [
        ("delivery","2024v1","2024-01-01","2025-01-01","2023-12-10","shipping_receipt","Shipping receipt required"),
        ("delivery","2025v2","2025-01-01",None,"2024-12-15","delivery_scan","Delivery scan required"),
        ("credit","2024v1","2024-01-01","2025-01-01","2023-12-10","refund_notice","Refund notice required"),
        ("credit","2025v2","2025-01-01",None,"2024-12-15","refund_trace","Refund trace required"),
    ]
]
# Fixed specification: expected output hand-set independently in these eight blocks.
GROUPS = [
    (10,"delivery","2024-07-02","shipping_receipt","delivery-2024v1","supported"),
    (10,"delivery","2025-07-02","delivery_scan","delivery-2025v2","supported"),
    (10,"credit","2024-07-02","refund_notice","credit-2024v1","supported"),
    (10,"credit","2025-07-02","refund_trace","credit-2025v2","supported"),
    (5,"delivery","2025-07-02",None,None,"missing_document"),
    (5,"credit","2025-07-02","refund_trace",None,"future_document"),
    (5,"delivery","2024-07-02","shipping_receipt",None,"conflicting_capture"),
    (5,"credit","2025-07-02","refund_trace",None,"missing_capture"),
]

def generate(prefix, groups):
    cases, gold = [], []
    for n,family,filing,required,policy,expected in groups:
        asof = "2025-07-16"
        year = filing[:4]
        for _ in range(n):
            i = len(cases)+1
            cid = f"{prefix}-{i:03}"
            token = f"capture-{prefix}-{i:03}"
            amount = 1013+i*197
            def record(tag, kind, note, available=None):
                return {"id":f"{cid}:{tag}","case_id":cid,"kind":kind,"text":note,
                        "available":available or f"{year}-07-03"}
            records = [record("filing","filing",f"Synthetic {family} filing; customer alias Echo {i % 5:02}.",filing)]
            if required:
                records.append(record("document",required,
                    f"Synthetic {required.replace('_',' ')} registered for {cid}.",
                    f"{year}-07-20" if expected=="future_document" else None))
            if expected!="missing_capture":
                records.append(record("capture","captured","Settled capture.")
                               | {"amount_minor":amount,"currency":"USD","payment_id":token})
            if expected=="conflicting_capture":
                records.append(record("correction","captured","Conflicting linked capture.")
                               | {"amount_minor":amount+50,"currency":"USD","payment_id":token})
            cases.append({"id":cid,"family":family,"filing":filing,"as_of":asof,
                          "alias":f"Echo {i % 5:02}","payment_id":token,"records":records})
            answer = None if expected!="supported" else {
                "policy_id":policy,"amount_minor":amount,"currency":"USD",
                "evidence_ids":[f"{cid}:filing",f"{cid}:capture",f"{cid}:document"]}
            gold.append({"case_id":cid,"expected":expected,"answer":answer})
    return cases, gold

def main():
    test, gold = generate("case",GROUPS)
    dev, _ = generate("dev",[(1, *g[1:]) for g in GROUPS])
    HERE.mkdir(exist_ok=True)
    for name, value in {"policy_corpus":POLICIES,"heldout_cases":test,"heldout_gold":gold,"dev_cases":dev}.items():
        (HERE / (name+".json")).write_text(json.dumps(value, indent=2, sort_keys=True)+"\n")
if __name__=="__main__":
    main()
