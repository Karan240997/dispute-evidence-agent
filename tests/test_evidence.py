import copy
from dataclasses import replace
import unittest

from evidence import AnalystQueue, Store, load, run, validate
from evaluate import assess, evaluate


class EvidenceTest(unittest.TestCase):
    def setUp(self):
        self.store = Store()

    def test_disjoint_frozen_fixtures_and_similar_alias(self):
        dev,eval_cases=load("dev_cases"),load("heldout_cases")
        self.assertTrue({c["id"] for c in dev}.isdisjoint({c["id"] for c in eval_cases}))
        self.assertEqual(eval_cases[0]["alias"],eval_cases[5]["alias"])
        scope=self.store.issue_scope("case-001")
        with self.assertRaises(PermissionError):
            self.store.access(scope,"case-006",scope.cutoff,"history")

    def test_scope_is_opaque_revocable_and_cutoff_locked(self):
        scope=self.store.issue_scope("case-001")
        with self.assertRaises(PermissionError):
            self.store.access(replace(scope,token="not-issued"),scope.case_id,scope.cutoff,"history")
        with self.assertRaises(PermissionError):
            self.store.access(scope,scope.case_id,"2025-08-10","history")
        self.store.revoke(scope)
        with self.assertRaises(PermissionError):
            self.store.access(scope,scope.case_id,scope.cutoff,"history")

    def test_superseded_policy_date_changes_required_artifact(self):
        old=run(self.store,"case-001")
        self.assertEqual(old["draft"]["claims"][0]["value"],"delivery-2024v1")
        cf=run(self.store,"case-001",what_if="2025-01-01")
        self.assertTrue(cf["what_if"])
        self.assertEqual(cf["draft"]["reason"],"missing_document")
        with self.assertRaises(ValueError):
            run(self.store,"case-001",what_if="2025-07-17")

    def test_end_exclusive_and_policy_availability(self):
        rows=load("policy_corpus")
        rows[1]["available"]="2025-07-17"
        out=run(Store(policies=rows),"case-011")
        self.assertEqual(out["draft"]["reason"],"no_unique_effective_policy")

    def test_requires_known_required_doc_payment_unambiguous(self):
        for id,reason in [("case-041","missing_document"),("case-048","missing_document"),
                          ("case-052","conflicting_capture"),("case-059","missing_capture")]:
            out=run(self.store,id)
            self.assertEqual(out["draft"]["reason"],reason)
            self.assertEqual(out["draft"]["claims"],[])
        self.assertEqual(run(self.store,"case-001",hidden="case-001:document")["draft"]["reason"],"missing_document")

    def test_retry_bounded_and_draft_queue_upsert(self):
        queue=AnalystQueue()
        outs=[run(self.store,"case-011",fault=f) for f in ("none","delay","duplicate")]
        self.assertTrue(all(o["draft"]==outs[0]["draft"] for o in outs))
        self.assertEqual(len({queue.propose(o) for o in outs}),1)
        timeout=run(self.store,"case-011",fault="unavailable")
        self.assertEqual([tr["status"] for tr in timeout["trace"] if tr["tool"]=="payments"],["timeout","timeout"])
        self.assertEqual(timeout["draft"]["reason"],"evidence_tool_incomplete")
        self.assertEqual(run(self.store,"case-011",fault="conflicting_duplicate")["draft"]["status"],"abstain")

    def test_citation_validator_checks_value_time_case_and_type(self):
        out=run(self.store,"case-001")
        for poison in (
            lambda p:p["draft"]["claims"][1].update(value=[99999,"USD"]),
            lambda p:p["draft"]["claims"][1].update(cite=["case-006:capture"]),
            lambda p:p["payments"][0].update(available="2025-08-01"),
            lambda p:p["draft"]["claims"][1].update(type="incorrect_type")
        ):
            data=copy.deepcopy(out)
            poison(data)
            self.assertEqual(validate(data)["status"],"abstain")

    def test_equal_amount_from_wrong_payment_does_not_validate(self):
        class MislinkedPaymentStore(Store):
            def access(self, scope, case_id, cutoff, tool, **kwargs):
                rows=super().access(scope,case_id,cutoff,tool,**kwargs)
                if tool=="payments":
                    # Preserve case, availability, amount and currency. Only the
                    # authoritative capture linkage differs.
                    rows=[r | {"payment_id":"different-capture-same-amount"} for r in rows]
                return rows

        clean=run(self.store,"case-001")
        self.assertEqual(clean["draft"]["status"],"draft")
        mislinked=run(MislinkedPaymentStore(),"case-001")
        self.assertEqual(mislinked["draft"],
                         {"status":"abstain","reason":"payment_reference_mismatch","claims":[]})

    def test_capture_citation_cannot_be_sourced_from_history_tool(self):
        out=run(self.store,"case-001")
        capture=out["payments"][0] | {"id":"case-001:history-capture-lookalike"}
        out["history"].append(capture)
        out["draft"]["claims"][1]["cite"]=[capture["id"]]
        self.assertEqual(validate(out)["reason"],"invalid_evidence_citation")

    def test_strict_citations_are_invariant_to_source_delivery_order(self):
        cases=load("heldout_cases")
        # Include equally valid, independently keyed records. Most frozen
        # cases have only one eligible document, so reversal alone is weak.
        for case in cases[:40]:
            document = next(r for r in case["records"] if r["kind"] not in {"filing", "captured"})
            case["records"].append(document | {"id": document["id"] + ":second"})
        reversed_cases = [c | {"records": list(reversed(c["records"]))} for c in cases]
        left, right = Store(cases=cases), Store(cases=reversed_cases)
        for case in cases:
            with self.subTest(case=case["id"]):
                a,b = run(left, case["id"]), run(right, case["id"])
                self.assertEqual(a["draft"],b["draft"])
                self.assertEqual(a["review_key"],b["review_key"])

    def test_cross_tool_evidence_identity_collision_fails_closed(self):
        rows=load("heldout_cases")
        records=rows[0]["records"]
        capture=next(row for row in records if row["kind"]=="captured")
        filing=next(row for row in records if row["kind"]=="filing")
        # Put the ambiguous identity on an additional row, rather than
        # replacing the main citation. An uncited collision still blocks.
        filing["id"]=capture["id"]
        records.append(filing | {"id": "a-unique-filing"})
        result=run(Store(cases=rows),"case-001")
        self.assertEqual(result["draft"], {"status":"abstain","reason":"ambiguous_evidence_identity","claims":[]})

    def test_evaluator_rejects_insufficient_cases_and_locked_gates(self):
        result,traces=evaluate()
        self.assertEqual(result["answerable"],40)
        self.assertEqual(result["requires_abstention"],20)
        self.assertEqual(result["arms"]["langgraph"]["fully_supported"],40)
        self.assertEqual(result["arms"]["langgraph"]["correct_abstentions"],20)
        self.assertEqual(result["arms"]["langgraph"]["correct_claims"],120)
        self.assertEqual(result["arms"]["unavailable"]["fully_supported"],0)
        self.assertEqual(result["stable_delay_duplicate_cases"],60)
        self.assertEqual(result["unique_review_proposals"],60)
        self.assertTrue(any(t["arm"]=="one_pass" for t in traces))


if __name__=="__main__":
    unittest.main()
