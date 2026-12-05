# Dispute Evidence Agent

**Evidence before disposition.** A simulated disputes specialist can ask what policy applied when a case was filed and what evidence is still missing. This read-only project never changes a payment, disposition, processor record, or external review queue.

**Decision:** Keep this a draft-only reviewer tool. Filing-effective lookup and
exact citation validation recovered 20 drafts that the simpler latest-policy
baseline withheld. That is useful evidence that the workflow handles version
changes in this fixture, not evidence that it can decide real disputes.

## Failure case: the right amount on the wrong capture

Separate partial captures on the same order can have the same amount and
currency. Matching by amount, customer, order, or even case alone can lead a
reviewer to cite the wrong settlement. A stable-looking draft is not evidence
that the money movement was correctly identified.

**Invariant:** The case header supplies the expected payment reference. Both
the retrieval join and the final validator enforce that reference. A
settlement citation must come from the payments read, with the exact reference
and matching minor units and currency. Mismatched payment rows yield an explicit
abstention even when all other fields agree; a lookalike record from history
cannot support the claim.

**Demo:** `make verify`, then run either focused regression with
`.venv/bin/python -m unittest discover -s tests -p test_evidence.py -k payment`
or `-k history_tool`. The in-process fixture checks a mislinked equal-value
capture and a lookalike history record; it does not model a live processor join,
multiple captures per dispute, or settlement-effective timestamps.

## Two-minute walkthrough

With Python 3.12 and Make, run `make demo` and open **http://127.0.0.1:8765**. The first run downloads pinned dependencies; after that the desk and evaluation are local, with no API key. To run without Make: `python3 -m venv .venv`, `.venv/bin/pip install -r requirements.lock`, then `.venv/bin/python serve.py`.

1. Start with **case-001**. Its mid-2024 delivery filing uses the 2024 rule although a 2025 rule is already published at its as-of cutoff. Inspect its three source-backed claims.
2. Change filing to **2025-01-01** and replay. This hypothetical filed-on date selects a different policy, so the original document no longer suffices. Alternatively restore **2024-07-02**, select **Hide shipping receipt**, and replay.
3. Restore visibility and select **Timeout once**. The second read recovers without changing the supported draft. **Payment tool unavailable** makes the draft abstain.
4. Export a trace or run **Load scorecard**. Try **case-052** to see unresolved ledger disagreement instead of a fabricated capture.

## What was measured

| Workflow (same 60 frozen cases) | Fully supported / 40 answerable | Correct abstentions / 20 | Correct / emitted claim citations |
| --- | ---: | ---: | ---: |
| One-pass local retrieval and template | 20 / 40 | 20 / 20 | 60 / 60 |
| LangGraph, scoped and validated | 40 / 40 | 20 / 20 | 120 / 120 |
| LangGraph with one timeout, then recovery | 40 / 40 | 20 / 20 | 120 / 120 |
| LangGraph with duplicate payment response | 40 / 40 | 20 / 20 | 120 / 120 |
| LangGraph with payment tool unavailable | 0 / 40 | 20 / 20 | no claims emitted |

The one-pass baseline has scoped reads but uses the latest published policy, not the filing-effective version. In this fixture that usually produces a conservative false abstention: high apparent citation accuracy alone hides recall loss. The graph fixes temporal selection and requires every material claim to match both its in-scope record and policy. This is an evaluation of the complete decision workflow, **not** an attribution of the gain to LangGraph or a claim about LLM accuracy.

Under delayed/duplicate delivery, all 60 draft and review keys stayed stable. An in-memory unique-key gate collapsed 180 simulated review proposals to 60. It does not simulate durable, distributed exactly-once behavior. A false-conflicting duplicate fails closed. The [raw scorecard](docs/evidence/scorecard.json) preserves local p95, CPU information, fixture hash, tool counts, denominator and zero external inference cost. [Captured disagreement traces](docs/evidence/disagreements.jsonl) include the cases lost by each arm. Each sample includes in-process graph compilation; these are not remote tool or LLM timings.

## Design and ownership

```text
case + as-of cutoff
   |-- case-scoped history
   |-- case-scoped payments (explicit payment ID)
   |-- policy family, publication cutoff, filing-effective interval
   v
compose typed claims -> verify cited identity, value and timeline
   v
draft for human review | reasoned abstention
```

- **Evidence access and drafting are separate.** The store resolves immutable
  case IDs, not customer aliases; exact opaque scope and cutoff are checked on
  every tool call. The same cutoff applies to source visibility and policy
  publication, while the filing date determines which policy was effective.
  Retrieval ranks only admissible policies. Zero or multiple effective matches
  are not resolved by ranking.
- **Stable claims, honest traces.** Eligible equivalent records are cited by
  earliest availability, then immutable ID. Reordering a delivery can change
  its recorded tool response hash, but cannot change the resulting draft.
  Nonidentical rows sharing one evidence ID fail closed, even across tools.
  A new regression exercised all 60 cases in both source orders, including
  40 with added equivalent evidence, with 60/60 identical drafts and proposal
  keys. This is stability across input order, not a claim about concurrent
  storage.
- **Review ownership.** The system proposes a draft; only an analyst decides
  disposition. The demo's in-memory review key deduplicates one case within
  one evaluation run, not an arbitrary later case revision. The separate
  PostgreSQL handoff below demonstrates a revisioned, atomic uniqueness
  boundary for synthetic review items, not a production disposition system.

## Failure and release gates

| Check | Behavior | Evidence |
| --- | --- | --- |
| Policy version changes at filing boundary, or is unavailable as of review | Use one version satisfying both timelines; otherwise abstain. | Cases 001/011 and temporal tests |
| Wrong case or evidence after cutoff | Exclude at the read boundary; also reject any invalid claim at validation. | Scope and citation tests |
| Tool timeout, unavailable or changed duplicate payload | Retry at most once for the injected timeout; if evidence is still incomplete, emit no claims. | Scorecard delay/unavailable arms and retry tests |
| Conflicting settlement evidence or reused cross-tool record identity | Abstain with a separate typed reason; never pick the first plausible value. | Case 052 and cross-tool identity regression |

**Before a production pilot:** freeze an independent policy-version/gold set,
including unfamiliar documents, boundary dates and incomplete case histories;
report coverage and false-supported rates separately with reviewer disagreement.
Require tenant isolation, durable review audit, retention controls, and replay
of real timeout/reordering paths before opening a shadow pilot. Monitor
abstention by reason, citation disagreements, review age and timeout budget.
If citation or isolation checks fail, block draft delivery and route the case
to the manual queue. None of these deployment gates are claimed complete here.

## Reproduce and inspect

```sh
make verify
.venv/bin/python evaluate.py --out local-output
```

The 60 [held-out case fixtures](data/heldout_cases.json), separate [gold](data/heldout_gold.json), eight [development cases](data/dev_cases.json) and [dated policies](data/policy_corpus.json) are fully synthetic and reproducibly generated by `python generate_fixtures.py`. The generator is not consumed by the runtime; the evaluator alone reads the gold. Synthetic case IDs are independent of similarly named customers. [ADR](docs/ADR-001-scoped-temporal-evidence.md) documents the tradeoff, failure drill and remaining gaps. [CI workflow](.github/workflows/ci.yml) installs the locked Python dependencies, reruns evaluation gates and checks fixture reproducibility.

## Scope and limits

This project runs **actual LangGraph** with a local deterministic template, hashed token-vector plus lexical retrieval, and no generative LLM, embeddings API, prompt tuning, or spend. The controlled fixture is too small and rules-based to measure open-domain behavior; no claim of real merchant, processor, legal or production data. Policy changes are invented. Timeout faults are injected responses, not measured network round trips. The server is for local demonstrations only; its internal per-run capability is not a replacement for organizational authentication/RBAC, immutable logging, isolation, encrypted retention, or independent policy sign-off. No automated or real final disposition is present.

## Durable analyst handoff

The graph still has only read tools. A separate worker saves its validated synthetic review trace to PostgreSQL. The primary key is the tenant, case and review revision. Concurrent redelivery leaves one row. A callback with different evidence under the same revision fails and preserves the first trace.

Install the locked dependencies and point the following commands at a disposable PostgreSQL 16 database. Set `REVIEW_DATABASE_URL` to its connection URI in your environment. The assignment below is configured by the demo operator. Requests can only select a case within that assignment.

```sh
export REVIEW_TENANT=demo-bank
export REVIEW_CASES=case-001,case-052
.venv/bin/python handoff.py init
.venv/bin/python handoff.py propose --case case-001
.venv/bin/python handoff.py propose --case case-001
.venv/bin/python serve.py
```

The second proposal returns `created: false`. Select case-001 on the review desk and click **View saved handoff** to inspect the original trace even after restarting the server. The desk lists saved revisions for the assigned case. Use `handoff.py show --case ... --revision ...` to inspect a specific trace from the CLI. Desk replays and what-if controls do not submit proposals. The operator configures tenant assignments and trusted synthetic sources. Anyone who can read or change the database directly is outside this local application-level isolation model.

Run `.venv/bin/python handoff_drill.py` on a disposable database to exercise two independent writer processes, worker death after commit and before acknowledgment, restart, and same-case-ID tenant separation. See the [PostgreSQL drill results](docs/evidence/handoff-postgres.json), [five new challenge cases and separate quality denominators](docs/evidence/handoff-challenge.json), and [CI runs](https://github.com/Karan240997/dispute-evidence-agent/actions/workflows/ci.yml). The separate 60-case benchmark above still measures its original in-memory gate. The handoff stores a review item only. An analyst retains authority over a final dispute decision.


## Compare revised evidence

With the database and demo assignment configured above, run the following commands. The demonstration creates an original capture and a correction of 17 minor units from synthetic fixtures. Both commands can be rerun.

```sh
.venv/bin/python revision_demo.py
.venv/bin/python serve.py
```

Choose **case-001**, then **View saved handoff**. Select **capture-corrected** to see which record and field changed. Select **capture-original** to inspect the first trace. For another trusted fixture and assignment, an operator can run `handoff.py revise --case CASE --parent OLD --revision NEW --case-fixture local-cases.json`. The browser only reads the resulting proposals.

The worker locks the expected parent in PostgreSQL and atomically inserts the new trace and its parent link. One parent can have one successor. An identical retry returns the committed result, changed evidence under the same successor ID conflicts, and an unchanged evidence set cannot create a revision. Independent proposals from earlier versions remain readable as roots. The original trace stays available alongside its correction.

`.venv/bin/python revision_drill.py` exercises two independent database connections presenting different corrections to one parent and verifies tenant isolation. [Measured race and replay results](docs/evidence/revision-race.json) are reproduced in CI. The race uses two local worker threads with independent PostgreSQL connections; the separate crash drill above uses independent operating-system processes.

With Playwright installed and the seeded desk running, `python tests/revision_browser_smoke.py` checks the original and corrected evidence at desktop and mobile widths. Set `CHROMIUM_BINARY` to use a local Chromium executable.


### Acknowledge the exact reviewed trace

Select the corrected handoff and copy its displayed SHA-256 into the shell variable `TRACE_SHA256`. To record a synthetic analyst receipt, set `REVIEW_ANALYST=demo-analyst` in the worker environment and run:

```sh
.venv/bin/python handoff.py ack --case case-001 --revision capture-corrected --trace-sha256 "$TRACE_SHA256"
```

Reload **View saved handoff** to see the receipt. The trusted demo operator supplies the analyst identity. The browser remains read-only. The receipt only records who reviewed that exact trace. It never changes the dispute disposition. Acknowledging and revising lock the same stored revision. If the correction commits first, the stale callback is rejected. If the receipt commits first, it remains on the old revision; the correction requires a new acknowledgment. An identical retry on a current revision adds no receipt.

`.venv/bin/python ack_drill.py` reproduces both commit orders and a simultaneous two-connection race. [Raw acknowledgment outcomes](docs/evidence/revision-acks.json) include separate counts for stale revisions, wrong trace digests and successful current-revision receipts.

## Frozen challenge for revised evidence

This separate challenge freezes the [32 inputs and gold labels](https://github.com/Karan240997/dispute-evidence-agent/blob/6aa186b9bd0f37bf2624d6f7be47a2a0345da883/data/decision_challenge.json) before the evaluator or scorecard. The graph receives each assigned case and its as-of cutoff. The scorer checks the output against the held-out label, including the exact abstention reason or all three claim values and source IDs.

| Authored category | Drafts / cases | Fully supported / answerable | Correct abstentions / required | Valid / emitted citations |
| --- | ---: | ---: | ---: | ---: |
| Corrected amounts | 6 / 8 | 6 / 6 | 2 / 2 | 18 / 18 |
| Changed policies | 5 / 8 | 5 / 5 | 3 / 3 | 15 / 15 |
| Missing evidence | 2 / 8 | 2 / 2 | 6 / 6 | 6 / 6 |
| Tenant collisions | 5 / 8 | 5 / 5 | 3 / 3 | 15 / 15 |
| Total | 18 / 32 | 18 / 18 | 14 / 14 | 54 / 54 |

The amount scenarios include authoritative replacements, an unresolved amount conflict, a future correction and a sibling payment. The scorecard also records the eight prior snapshot drafts for inspection. The PostgreSQL fixture uses the same case and revision key across two independently scoped desks in each of four pairs. All four isolated the first write, accepted the second tenant’s own review and returned the expected eight owner-specific drafts. These designed cases exercise fixed behaviors. They cannot estimate accuracy or isolation failure rates on new data.

Run `python evaluate_decisions.py` for the LangGraph evaluation. With a disposable PostgreSQL database in `REVIEW_DATABASE_URL`, run `python evaluate_decisions.py --postgres` to include persisted tenant checks and compare its JSON with the [recorded outcomes](docs/evidence/decision-challenge.json). The normal unittest suite repeats the comparison and exercises PostgreSQL whenever the environment provides it.

### Replay out-of-order corrections

Run `python correction_replay.py` with `REVIEW_DATABASE_URL` set to a disposable PostgreSQL database. The drill delivers three corrections to a single synthetic capture in all six possible orders. It retries a missing parent in the original delivery order and treats a conflicting successor as a permanent conflict. The caller owns redelivery. PostgreSQL stores committed revisions and receipts.

Across the six runs, eight initially deferred corrections recovered, eighteen duplicate corrections added no revisions and eighteen stale acknowledgment attempts were rejected. The original analyst receipt stayed on the root. The final analyst receipt was attached to the 1,222-minor-unit tip in each run. The API and desk list revisions in parent-to-child order within each independent chain, including when revision names sort differently. See the [per-order results](docs/evidence/correction-replay.json).

This bounded drill reopens the desk with fresh connections. It does not exercise a durable message broker, arbitrary graph fan-out or production payment traffic.

## Who retries a correction after its sender exits?

Run `python inbox_drill.py` with `REVIEW_DATABASE_URL` pointing to a disposable PostgreSQL database. The drill terminates a sender immediately after it commits a correction whose parent is missing. After the parent arrives, a worker exits after writing the successor and queue state but before commit. Two replacement consumers then drain the durable inbox. Check the JSON result against `docs/evidence/durable-inbox.json`.

An internal producer sets the existing trusted `REVIEW_TENANT` and `REVIEW_CASES` configuration, initializes with `python correction_inbox.py init`, and submits a changed synthetic case with `python correction_inbox.py enqueue --case case-001 --parent original --revision corrected --case-fixture corrected-cases.json`. A separately started `python correction_inbox.py drain --case case-001` applies currently eligible entries for that assignment. Enqueue freezes the admitted trace. The worker locks one eligible command, links its immutable revision and marks the command applied in the same PostgreSQL transaction. A conflicting sibling remains inspectable as a conflict. Prior analyst receipts retain their exact revision.

A drain pass exits when it finds no unlocked eligible work. Schedule repeat passes to pick up newly visible parents or work left by a dead consumer. The worker below automates those passes. The inbox has no external broker or expiry policy. Operators must inspect indefinitely waiting commands and retained evidence.

### Polling for a late parent

Run `python correction_inbox.py init` once for the database upgrade. New receipts receive a database timestamp at admission. Existing receipts keep an unknown admission time. Start a trusted worker with the same `REVIEW_DATABASE_URL`, `REVIEW_TENANT` and comma-separated `REVIEW_CASES` configuration:

```sh
python inbox_worker.py --interval 5 --batch-size 25 --overdue-seconds 3600
```

Every pass attempts at most 25 eligible commands per assigned case, then emits one JSON line and waits five seconds before the next pass. Add `--passes 1` for a single bounded pass. The pass reports applied and conflicting corrections, the number waiting on a missing parent, the overdue subset and the subset whose age is unknown. The first case revision to inspect is selected from unknown-age receipts first, then by oldest receipt. This diagnostic contains revision IDs and omits the evidence payload. Counts cover this assignment. Other ready work, locked commands and historical conflicts fall outside the missing-parent count. A parent that arrives while the worker is idle becomes eligible on a later pass. The worker never expires the correction or acknowledges an analyst revision.

Use `python inbox_poll_drill.py` with a disposable PostgreSQL database to watch the same running worker recover two corrections after their parent arrives. The synthetic fixture backdates one receipt to test aging. The bounded batch spreads the two applications across passes. A parent present in a different tenant leaves the queued commands untouched. Keep the worker under external process supervision for restarts; this demo does not implement alert delivery, automatic expiry or retention.

### Escalate a missing parent once

Run `python correction_inbox.py init` with the trusted assignment configuration when upgrading. Each polling pass marks up to `--batch-size` overdue missing-parent commands per assigned case. A mark records when a worker first observed that condition. `new_escalations` counts new receipts in the pass; `escalated_open` counts marked commands still missing their parent. An unknown admission time stays available for inspection without triggering an age-based mark. Independent consumers use row locks to avoid duplicate marks, and eventual recovery preserves the timestamp.

Run `python escalation_drill.py` against a disposable PostgreSQL database. Two concurrent sweeps compete for one explicitly backdated eligible command. Inspect the original receipt after its parent arrives. This durable database marker provides an audit point for a future notification integration. The drill makes no external delivery or paging claim.
