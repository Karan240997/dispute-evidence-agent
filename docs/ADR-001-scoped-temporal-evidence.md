# ADR 001: Separate evidence authorization from review synthesis

**Status:** accepted for the synthetic first release.

## Decision

A five-node LangGraph sequence reads case history, linked payments, and policy; composes a draft; then validates each claim. Each tool call receives an opaque, revocable case/cutoff token. The source rejects requests outside that exact scope, filters future source timestamps, and joins payments on explicit payment ID rather than customer alias. For policy it enforces publication date at the cutoff independently from the filing date's effective interval: `start <= filing < end`. Lexical overlap and a deterministic 64-dimensional token-hash cosine rank results **after** admissibility. If more than one policy version remains applicable, abstain rather than hiding the conflict with ranking.

A draft cites the selected policy ID and effective date and cites exact case records for three typed claims. Validation checks the material claim values, permitted versions, citation type/class, case membership and timestamp rather than merely searching for a citation-like string. The runtime does not consume the gold. What-if filing overrides are clearly marked and never alter the original fixture.

## Alternatives and failure drill

A simpler one-pass baseline assembles the same read-scope data into a single templated response, picking the latest published policy. This is cheaper in local overhead but loses older-policy cases when the latest version requires different proof. A pure rule engine is equally plausible for this small synthetic state machine; the graph makes tool failures and validation lifecycle explicit, but does not establish that an agent platform is needed.

Case 001 has a historical shipping receipt. Case 006 shares its customer alias but a different case and payment ID. Cross-scope lookup is refused. For a timeout on linked payments, make at most one retry; same-ID identical response delivery is safe, changed contents fail closed. If the payment read stays unavailable after two attempts, the workflow returns `evidence_tool_incomplete` with an empty claim list. Two conflicting settled values for the same payment produce no confident claim. The human always owns the final disposition.

The offline evaluator repeats the same cases with both transient faults. Its proposal key is derived from case plus evaluation run so delivery retries do not multiply local review items. This is modeled with a single-process dictionary. The [PostgreSQL handoff](reviewer-handoff.md) separately exercises tenant-scoped revision keys, redelivery and concurrent updates on synthetic cases. A production pilot still needs independent policies, real network fault tests and a privacy review. An LLM version would need structured generation, claim verification, and safety evaluations independent of its own training and prompt-selection data. No production authorization or offsets are modeled.

### Durable handoff follow-up

A separate trusted worker now binds an evidence source to a configured tenant and case assignment before running the graph. PostgreSQL stores the resulting trace under a composite primary key. On redelivery, the worker compares the trace against the first committed review and rejects conflicting evidence. The graph receives no queue or database credentials. The loopback desk can display an assigned saved trace; it cannot insert a review or change a final disposition. The [worker crash and concurrency drill](evidence/handoff-postgres.json) uses real PostgreSQL and separate client processes. These are application-level isolation tests in a synthetic local deployment, with no organizational identity provider or database row-level security.
