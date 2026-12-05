# Store and review a synthetic handoff

The LangGraph workflow only reads evidence. A separate worker saves its validated synthetic review trace to PostgreSQL. The primary key is the tenant, case and review revision. Concurrent redelivery leaves one row. A callback with different evidence under the same revision fails and preserves the first trace.

Run these commands from the repository root after installing the [locked dependencies](../requirements.lock) with `make verify`. Use a disposable PostgreSQL 16 database. Set `REVIEW_DATABASE_URL` to its connection URI in your environment. The demo operator configures the assignment below. Requests can only select a case within that assignment.

```sh
export REVIEW_TENANT=demo-bank
export REVIEW_CASES=case-001,case-052
.venv/bin/python handoff.py init
.venv/bin/python handoff.py propose --case case-001
.venv/bin/python handoff.py propose --case case-001
.venv/bin/python serve.py
```

The second proposal returns `created: false`. Select case-001 on the review desk and click **View saved handoff** to inspect the original trace even after restarting the server. The desk lists saved revisions for the assigned case. Use `handoff.py show --case ... --revision ...` to inspect a specific trace from the CLI. Desk replays and what-if controls do not submit proposals. The operator configures tenant assignments and trusted synthetic sources. Anyone who can read or change the database directly is outside this local application-level isolation model.

Run `.venv/bin/python handoff_drill.py` on a disposable database to exercise two independent writer processes, worker death after commit and before acknowledgment, restart, and same-case-ID tenant separation. See the [PostgreSQL drill results](evidence/handoff-postgres.json), [five new challenge cases and separate quality denominators](evidence/handoff-challenge.json), and [CI runs](https://github.com/Karan240997/dispute-evidence-agent/actions/workflows/ci.yml). The [60-case benchmark](../README.md#read-the-scorecard) measures its own in-memory gate. The handoff stores a review item only. An analyst retains authority over a final dispute decision.

## Compare revised evidence

With the database and demo assignment configured for the worker, run the following commands. The demonstration creates an original capture and a correction of 17 minor units from synthetic fixtures. Both commands can be rerun.

```sh
.venv/bin/python revision_demo.py
.venv/bin/python serve.py
```

Choose **case-001**, then **View saved handoff**. Select **capture-corrected** to see which record and field changed. Select **capture-original** to inspect the first trace. For another trusted fixture and assignment, an operator can run `handoff.py revise --case CASE --parent OLD --revision NEW --case-fixture local-cases.json`. The browser only reads the resulting proposals.

The worker locks the expected parent in PostgreSQL and atomically inserts the new trace and its parent link. One parent can have one successor. An identical retry returns the committed result, changed evidence under the same successor ID conflicts, and an unchanged evidence set cannot create a revision. Independent proposals from earlier versions remain readable as roots. The original trace stays available alongside its correction.

`.venv/bin/python revision_drill.py` exercises two independent database connections presenting different corrections to one parent and verifies tenant isolation. [Measured race and replay results](evidence/revision-race.json) are reproduced in CI. The race uses two local worker threads with independent PostgreSQL connections; the separate crash drill above uses independent operating-system processes.

With Playwright installed and the seeded desk running, `python tests/revision_browser_smoke.py` checks the original and corrected evidence at desktop and mobile widths. Set `CHROMIUM_BINARY` to use a local Chromium executable.

## Acknowledge the exact reviewed trace

Select the corrected handoff and copy its displayed SHA-256 into the shell variable `TRACE_SHA256`. To record a synthetic analyst receipt, set `REVIEW_ANALYST=demo-analyst` in the worker environment and run:

```sh
.venv/bin/python handoff.py ack --case case-001 --revision capture-corrected --trace-sha256 "$TRACE_SHA256"
```

Reload **View saved handoff** to see the receipt. The trusted demo operator supplies the analyst identity. The browser remains read-only. The receipt only records who reviewed that exact trace. It never changes the dispute disposition. Acknowledging and revising lock the same stored revision. If the correction commits first, the stale callback is rejected. If the receipt commits first, it remains on the old revision; the correction requires a new acknowledgment. An identical retry on a current revision adds no receipt.

`.venv/bin/python ack_drill.py` reproduces both commit orders and a simultaneous two-connection race. [Raw acknowledgment outcomes](evidence/revision-acks.json) include separate counts for stale revisions, wrong trace digests and successful current-revision receipts.

## Run the revision challenge with PostgreSQL

With the same disposable database available in `REVIEW_DATABASE_URL`, run `.venv/bin/python evaluate_decisions.py --postgres` to include all four cross-tenant pairs. Compare its output to the [recorded 32-case challenge](evidence/decision-challenge.json). The original 60-case benchmark, this 32-case challenge and the [five-case handoff challenge](evidence/handoff-challenge.json) each have separate fixtures and denominators.

## Replay out-of-order corrections

Run `python correction_replay.py` with `REVIEW_DATABASE_URL` set to a disposable PostgreSQL database. The drill delivers three corrections to a single synthetic capture in all six possible orders. It retries a missing parent in the original delivery order and treats a conflicting successor as a permanent conflict. The caller owns redelivery. PostgreSQL stores committed revisions and receipts.

Across the six runs, eight initially deferred corrections recovered, eighteen duplicate corrections added no revisions and eighteen stale acknowledgment attempts were rejected. The original analyst receipt stayed on the root. The final analyst receipt was attached to the 1,222-minor-unit tip in each run. The API and desk list revisions in parent-to-child order within each independent chain, including when revision names sort differently. See the [per-order results](evidence/correction-replay.json).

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
