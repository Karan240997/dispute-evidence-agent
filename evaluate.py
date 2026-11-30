"""Score frozen cases and recurring fault streams; do not use gold at inference time."""
import argparse
import json
import math
from pathlib import Path
import platform
import os
import time
from importlib.metadata import version

from evidence import AnalystQueue, Store, digest, load, run


def assess(case, gold, result):
    out = result["draft"]
    claims = out["claims"]
    answer = gold["answer"]
    expected = {}
    if answer:
        expected = {
            "effective_policy": (answer["policy_id"],answer["evidence_ids"][0]),
            "settled_capture": ([answer["amount_minor"],answer["currency"]],answer["evidence_ids"][1]),
            "required_document": (None,answer["evidence_ids"][2])
        }
    row_map = {r["id"]:r for r in case["records"]
               if r["case_id"]==case["id"] and r["available"]<=case["as_of"]}
    correct = 0
    for claim in claims:
        if (answer is None or claim["policy_id"]!=answer["policy_id"] or
            claim["type"] not in expected):
            continue
        value,rid = expected[claim["type"]]
        if (claim["cite"]==[rid] and rid in row_map and
            claim["policy_effective"]==answer["policy_id"].split("-")[1][:4]+"-01-01" and
            claim["value"]==(row_map[rid]["kind"] if value is None else value)):
            correct+=1
    supported = bool(answer and out["status"]=="draft" and len(claims)==correct==3 and
                     set(c["type"] for c in claims)==set(expected))
    true_abstention = not answer and out["status"]=="abstain"
    return supported, true_abstention, correct, len(claims)


def machine_spec():
    cpu = None
    if platform.system() == "Linux":
        info = Path("/proc/cpuinfo").read_text()
        cpu = next((line.split(":",1)[1].strip() for line in info.splitlines()
                    if line.startswith("model name")), None)
    return {"model":cpu or platform.processor() or "unknown",
            "visible_cpu_count":os.cpu_count()}


def evaluate():
    cases,gold=load("heldout_cases"),load("heldout_gold")
    assert {c["id"] for c in cases}=={g["case_id"] for g in gold} and len(cases)==len(gold)==60
    gmap = {g["case_id"]:g for g in gold}
    answerable = sum(g["answer"] is not None for g in gold)
    store = Store()
    queue = AnalystQueue()
    traces = []
    results = {}
    stats = {}
    for label,baseline,fault in (
        ("one_pass",True,"none"),("langgraph",False,"none"),
        ("delayed",False,"delay"),("duplicated",False,"duplicate"),
        ("unavailable",False,"unavailable"),("identity_conflict",False,"conflicting_duplicate")
    ):
        counts={"fully_supported":0,"correct_abstentions":0,"correct_claims":0,"emitted_claims":0,
                "drafts_on_answerable":0,"tool_attempts":0}
        latencies=[]
        results[label]={}
        for case in cases:
            start=time.perf_counter_ns()
            r=run(store,case["id"],fault=fault,baseline=baseline,evaluation_run="fixture-v1")
            latencies.append((time.perf_counter_ns()-start)/1e6)
            predicted=assess(case,gmap[case["id"]],r)
            results[label][case["id"]]=r
            for key, qty in zip(list(counts),predicted): counts[key]+=qty
            counts["drafts_on_answerable"]+=int(gmap[case["id"]]["answer"] is not None and r["draft"]["status"]=="draft")
            counts["tool_attempts"]+=len(r["trace"])
            if not any(predicted[:2]):
                traces.append({"arm":label,"case_id":case["id"],"gold_status":gmap[case["id"]]["expected"],
                               "draft":r["draft"],"trace":r["trace"]})
            if label in {"langgraph","delayed","duplicated"}:
                queue.propose(r)
        stats[label] = counts | {"p95_ms":round(sorted(latencies)[math.ceil(len(latencies)*.95)-1],3),
                                "external_cost_usd":0}
    normal=results["langgraph"]
    stable=sum(normal[k]["draft"]==results["delayed"][k]["draft"]==results["duplicated"][k]["draft"]
               and normal[k]["review_key"]==results["delayed"][k]["review_key"]==results["duplicated"][k]["review_key"]
               for k in normal)
    return {"fixture_sha256":digest({"cases":cases,"gold":gold,"policies":load("policy_corpus")}),
            "answerable":answerable,"requires_abstention":len(cases)-answerable,
            "stable_delay_duplicate_cases":stable,"unique_review_proposals":len(queue.drafts),
            "review_proposal_attempts":len(cases)*3,"arms":stats,
            "runtime":{"python":platform.python_version(),"langgraph":version("langgraph"),"machine":platform.machine(),
                       "system":platform.system(),"cpu":machine_spec(),"measurement":"in-process wall clock incl. graph compilation, this run only"}},traces


if __name__=="__main__":
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("--out",type=Path,default=Path("local-output"))
    a=p.parse_args()
    result,traces=evaluate()
    a.out.mkdir(parents=True,exist_ok=True)
    (a.out/"scorecard.json").write_text(json.dumps(result,indent=2)+"\n")
    (a.out/"disagreements.jsonl").write_text("".join(json.dumps(t)+"\n" for t in traces))
    print(json.dumps(result,indent=2))
    assert result["arms"]["langgraph"]["fully_supported"]>=36
    assert result["arms"]["langgraph"]["correct_abstentions"]>=18
    assert result["stable_delay_duplicate_cases"]==60 and result["unique_review_proposals"]==60
