"""Synthetic, read-only dispute evidence. No remote models or services."""
from __future__ import annotations

from dataclasses import dataclass
from datetime import date
from hashlib import blake2b, sha256
from pathlib import Path
import copy
import json
import math
import re
import secrets
from typing import TypedDict

from langgraph.graph import END, START, StateGraph
from langsmith import tracing_context

DATA = Path(__file__).resolve().parent / "data"
MODEL = "local-template-v1"
TOOLS = ("history", "payments", "policies")
FAULTS = ("none", "delay", "duplicate", "unavailable", "conflicting_duplicate")


def load(name):
    return json.loads((DATA / (name + ".json")).read_text())


def canonical(value):
    return json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=True)


def digest(value):
    return sha256(canonical(value).encode()).hexdigest()


def iso_day(value):
    parsed = date.fromisoformat(value)
    if parsed.isoformat() != value:
        raise ValueError("expected canonical YYYY-MM-DD date")
    return parsed


def terms(value):
    return re.findall(r"[a-z]+", value.lower())


def vector(words):
    result = [0] * 64
    for word in words:
        result[blake2b(word.encode(), digest_size=1).digest()[0] % 64] += 1
    return result


def rank(query, row):
    q, p = terms(query), terms(row["text"])
    lex = len(set(q) & set(p)) / max(1, len(set(q)))
    a,b = vector(q),vector(p)
    cosine = sum(x*y for x,y in zip(a,b)) / (math.hypot(*a)*math.hypot(*b) or 1)
    return (-(lex + cosine), row["id"])


@dataclass(frozen=True)
class Scope:
    token: str
    case_id: str
    cutoff: str


class Store:
    def __init__(self, cases=None, policies=None):
        rows = cases if cases is not None else load("heldout_cases") + load("dev_cases")
        self._cases = {r["id"]: copy.deepcopy(r) for r in rows}
        if len(self._cases) != len(rows):
            raise ValueError("duplicate case ID")
        self._policies = copy.deepcopy(policies if policies is not None else load("policy_corpus"))
        self._scopes = {}

    def issue_scope(self, case_id, cutoff=None):
        case = self._cases[case_id]
        cutoff = cutoff or case["as_of"]
        if not case["filing"] <= cutoff <= case["as_of"]:
            raise PermissionError("cutoff is outside the case window")
        iso_day(cutoff)
        s = Scope(secrets.token_urlsafe(20),case_id,cutoff)
        self._scopes[s.token] = s
        return s

    def revoke(self, scope):
        self._scopes.pop(scope.token,None)

    def access(self, scope, case_id, cutoff, tool, *, policy_date=None, hidden=None):
        if (self._scopes.get(scope.token) != scope or scope.case_id != case_id or scope.cutoff != cutoff
                or tool not in TOOLS):
            raise PermissionError("scope/case/cutoff/tool mismatch")
        case = self._cases[case_id]
        if tool == "policies":
            rows = [p for p in self._policies if p["family"] == case["family"] and p["available"] <= cutoff]
            if policy_date is not None:
                if iso_day(policy_date) > iso_day(cutoff):
                    raise ValueError("filing date cannot follow the as-of cutoff")
                rows = [p for p in rows if p["effective"] <= policy_date and
                        (p["end"] is None or policy_date < p["end"])]
            query = f"{case['family']} dispute evidence verify required"
            return copy.deepcopy(sorted(rows, key=lambda row: rank(query,row)))
        rows = [r for r in case["records"] if r["case_id"] == case_id and r["available"] <= cutoff
                and (r["kind"] != "captured" if tool == "history" else
                     r["kind"] == "captured" and r["payment_id"] == case["payment_id"])]
        return copy.deepcopy([r for r in rows if r["id"] != hidden])

    def header(self, scope):
        if self._scopes.get(scope.token) != scope:
            raise PermissionError("invalid scope")
        c = self._cases[scope.case_id]
        return {k:c[k] for k in ("id","filing","family","as_of","payment_id")}


def safe_retries(store, scope, tool, trace, fault, policy_date=None, hidden=None, policy_strict=True):
    for attempt in (1,2):
        if tool == "payments" and (fault == "unavailable" or (fault == "delay" and attempt == 1)):
            trace.append({"tool":tool,"attempt":attempt,"status":"timeout","records":[]})
            continue
        rows = store.access(scope,scope.case_id,scope.cutoff,tool,
                            policy_date=policy_date if policy_strict else None,hidden=hidden)
        if tool=="payments" and rows and fault in ("duplicate","conflicting_duplicate"):
            rows += [rows[0] if fault=="duplicate" else rows[0] | {"amount_minor":rows[0]["amount_minor"]+1}]
        unique = {}
        for row in rows:
            rid = row["id"]
            if rid in unique and unique[rid] != row:
                trace.append({"tool":tool,"attempt":attempt,"status":"identity_conflict",
                              "response_sha256":digest(rows),"records":rows})
                return None
            unique[rid] = row
        trace.append({"tool":tool,"attempt":attempt,"status":"ok","response_sha256":digest(rows),"records":rows,
                      "duplicate_count":len(rows)-len(unique)})
        return list(unique.values())
    return None


class State(TypedDict, total=False):
    case_id: str
    cutoff: str
    filing: str
    expected_payment_id: str
    history: list | None
    payments: list | None
    policies: list | None
    trace: list
    draft: dict


def abstain(reason):
    return {"status":"abstain","reason":reason,"claims":[]}


def render(state, strict=True):
    history,payments,policies = (state.get(tool) for tool in TOOLS)
    if any(r is None for r in (history,payments,policies)):
        return abstain("evidence_tool_incomplete")
    if not policies or (strict and len(policies)!=1):
        return abstain("no_unique_effective_policy")
    policy = policies[0] if strict else max(policies,key=lambda p:p["available"])
    docs = [h for h in history if h["kind"]==policy["required"]]
    filing = [h for h in history if h["kind"]=="filing"]
    if not payments:
        return abstain("missing_capture")
    if strict and len({(p["amount_minor"],p["currency"]) for p in payments})!=1:
        return abstain("conflicting_capture")
    if not filing or not docs:
        return abstain("missing_document")
    # Strict citations are deterministic even when independent tools return
    # equivalent rows in a different order. The legacy baseline stays fixed.
    def choose(rows):
        return min(rows, key=lambda row: (row["available"], row["id"])) if strict else rows[0]
    p,d,f = map(choose, (payments, docs, filing))
    return {
        "status":"draft","reason":"analyst_review_only",
        "claims":[
            {"type":"effective_policy","value":policy["id"],"cite":[f["id"]],
             "policy_id":policy["id"],"policy_effective":policy["effective"]},
            {"type":"settled_capture","value":[p["amount_minor"],p["currency"]],"cite":[p["id"]],
             "policy_id":policy["id"],"policy_effective":policy["effective"]},
            {"type":"required_document","value":d["kind"],"cite":[d["id"]],
             "policy_id":policy["id"],"policy_effective":policy["effective"]},
        ]
    }


def validate(state):
    draft=state["draft"]
    if draft["status"]=="abstain":
        return draft
    expected_payment_id = state.get("expected_payment_id")
    if not expected_payment_id or any(
        row.get("payment_id") != expected_payment_id or row.get("kind") != "captured"
        for row in state["payments"]
    ):
        return abstain("payment_reference_mismatch")
    valid = {}
    for tool in TOOLS[:2]:
        for row in state[tool]:
            if row["case_id"] != state["case_id"] or row["available"] > state["cutoff"]:
                continue
            prior = valid.get(row["id"])
            if prior is not None and prior != row:
                return abstain("ambiguous_evidence_identity")
            valid[row["id"]] = row
    policy, = state["policies"]
    if not (policy["effective"] <= state["filing"] and (not policy["end"] or state["filing"]<policy["end"])
            and policy["available"] <= state["cutoff"]):
        return abstain("invalid_policy_citation")
    trusted_capture_ids = {row["id"] for row in state["payments"]}
    def content_matches(claim, r):
        match claim["type"]:
            case "effective_policy": return r["kind"]=="filing" and claim["value"]==policy["id"]
            case "settled_capture":
                return (r["id"] in trusted_capture_ids and r.get("payment_id") == expected_payment_id
                        and r["kind"] == "captured"
                        and claim["value"] == [r["amount_minor"], r["currency"]])
            case "required_document": return claim["value"]==r["kind"]==policy["required"]
            case _: return False
    claims = draft["claims"]
    if sorted(c["type"] for c in claims) != ["effective_policy","required_document","settled_capture"]:
        return abstain("invalid_claim_set")
    for claim in claims:
        if (claim["policy_id"]!=policy["id"] or claim["policy_effective"]!=policy["effective"] or
            not claim["cite"] or any(c not in valid or not content_matches(claim, valid[c]) for c in claim["cite"])):
            return abstain("invalid_evidence_citation")
    return draft


def run(store, case_id, *, cutoff=None, what_if=None, hidden=None, fault="none", baseline=False, evaluation_run="demo"):
    if fault not in FAULTS:
        raise ValueError("unknown fault")
    scope = store.issue_scope(case_id,cutoff)
    try:
        c = store.header(scope)
        filing = what_if or c["filing"]
        if iso_day(filing)>iso_day(scope.cutoff):
            raise ValueError("filing date cannot follow the as-of cutoff")
        state = {"case_id":case_id,"cutoff":scope.cutoff,"filing":filing,
                 "expected_payment_id":c["payment_id"],"trace":[]}
        def node(tool):
            def execute(s):
                trace = list(s["trace"])
                rows = safe_retries(store,scope,tool,trace,fault,filing,hidden,not baseline)
                return {tool:rows,"trace":trace}
            return execute
        if baseline:
            # One retrieval bundle + one template call, no per-claim/filing-date validator.
            for tool in TOOLS:
                state.update(node(tool)(state))
            state["draft"]=render(state,False)
        else:
            g=StateGraph(State)
            for tool in TOOLS:
                g.add_node("read_"+tool,node(tool))
            g.add_node("compose", lambda s:{"draft":render(s)})
            g.add_node("validate", lambda s:{"draft":validate(s)})
            chain=[START,*["read_"+tool for tool in TOOLS],"compose","validate",END]
            for a,b in zip(chain,chain[1:]):
                g.add_edge(a,b)
            with tracing_context(enabled=False):
                state=g.compile().invoke(state, config={"recursion_limit":12})
        review_key = digest([evaluation_run,case_id])[:24]
        state |= {"model":MODEL,"workflow":"one-pass" if baseline else "langgraph",
                  "review_key":review_key,"what_if":what_if is not None,"external_cost_usd":0,
                  "retrieval_bundles":1 if baseline else None}
        return state
    finally:
        store.revoke(scope)


class AnalystQueue:
    """In-memory upsert of review proposals only. Never makes a final disposition."""
    def __init__(self):
        self.drafts={}

    def propose(self, result):
        self.drafts.setdefault(result["review_key"], result["draft"])
        return result["review_key"]
