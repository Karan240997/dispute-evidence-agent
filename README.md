# Dispute Evidence Agent

A deterministic LangGraph evaluation harness for evidence-backed dispute drafts. It uses a local template and makes **no LLM calls**. Given a synthetic case, the graph either drafts three claims with source IDs or returns an abstention reason for an analyst. Only the analyst can decide the dispute.

On **60 frozen synthetic cases**, the graph produced fully supported drafts for **40 of 40 answerable cases** and correctly abstained on **20 of 20 that required abstention**. A one-pass template supported 20 of the same 40 answerable cases. These counts measure retrieval, temporal policy selection, and validation against authored gold labels. [Recorded scorecard](docs/evidence/scorecard.json) · [Scoring code](evaluate.py)

[Run a case](#run-a-case) · [Follow the evidence](#follow-the-evidence) · [Read the scorecard](#read-the-scorecard) · [Reproduce the checks](#reproduce-the-checks) · [Inspect the handoff](docs/reviewer-handoff.md)

## Run a case

With Python 3.12 and Make, run `make demo` and open <http://127.0.0.1:8765>. The first run installs the [locked dependencies](requirements.lock). Subsequent replays run locally without API keys. Without Make, create a virtual environment, install the lockfile and run `serve.py`.

| In the review desk | What you can verify |
| --- | --- |
| Open **case-001** with its original filing date, July 2, 2024. | The delivery policy effective at filing accepts a shipping receipt. The draft cites the filing, a 1,210-minor-unit USD capture, and the receipt. |
| Change the filing date to **January 1, 2025** and replay. | Both policy versions were visible at the July 16, 2025 review cutoff. Only the later version applies to this hypothetical filing and requires a delivery scan. The existing receipt cannot support the draft. |
| Restore the original date and select **Timeout once**, then **Payment tool unavailable**. | The first replay recovers on its second payment read. The second replay exhausts its read budget and emits an abstention with no claims. |
| Open **case-052** and inspect its payment trace. | Conflicting settlement values prevent a supported draft. The desk leaves disposition to the analyst. |

Use **Export trace** to inspect the evidence returned for a replay. The **Hide shipping receipt** control exercises missing evidence on case-001 without modifying its source records.

## Follow the evidence

```mermaid
flowchart TD
    A["Case ID, filing date and review cutoff"] --> B["Read scoped case history"]
    B --> C["Read payments by expected capture ID"]
    C --> D["Read policy available at cutoff and effective at filing"]
    D --> E["Compose three typed claims or an abstention"]
    E --> F{"Can the validator support every claim?"}
    F -->|Yes| G["Draft and exact source IDs for analyst review"]
    F -->|No| H["Abstention reason and empty claim list"]
```

The graph uses five sequential nodes for three reads, composition and validation. Each tool checks the same case and cutoff. Policy ranking runs only after filtering by family, publication time, and effective interval. The local retrieval score combines lexical overlap with a deterministic token hash. Gold answers are available only to the evaluator. [Workflow and validator](evidence.py) · [Design decision](docs/ADR-001-scoped-temporal-evidence.md)

Two partial captures can share an amount and currency. The payments read must join the expected payment ID, and the validator must trace the claimed amount back to that read. A history record with the same value cannot substitute for it. Equivalent admissible records resolve by earliest availability and then immutable ID; conflicting reuse of an ID causes abstention. [Payment, citation and record-order regressions](tests/test_evidence.py)

## Read the scorecard

A draft is **fully supported** only if all three expected claim types, values, policy references and case evidence IDs match. For the 60-case evaluation, a **correct abstention** is an abstention on a case whose gold label contains no answer. The separate 32-case challenge below also checks the exact reason. Citation counts use the number of claims actually emitted as their denominator.

| Workflow or injected payment fault | Supported drafts / 40 answerable | Correct abstentions / 20 required | Correct citations / emitted | Tool attempts across 60 cases |
| --- | ---: | ---: | ---: | ---: |
| One-pass, latest published policy | 20/40 | 20/20 | 60/60 | 180 |
| LangGraph, filing-effective policy and validator | 40/40 | 20/20 | 120/120 | 180 |
| One timeout, then successful retry | 40/40 | 20/20 | 120/120 | 240 |
| Identical payment response delivered twice | 40/40 | 20/20 | 120/120 | 180 |
| Payment read unavailable | 0/40 | 20/20 | 0 emitted | 240 |
| Duplicate ID carrying conflicting values | 0/40 | 20/20 | 0 emitted | 180 |

Both normal arms read case-scoped records. The baseline picks the latest published policy and uses a single template without the graph’s per-claim validator. That choice withholds 20 drafts when a later policy asks for a different document. Both arms cite every claim they emit correctly, so citation precision alone hides this loss of coverage. The comparison changes policy selection and validation together. It cannot isolate the effect of LangGraph as a framework. [Recorded disagreements](docs/evidence/disagreements.jsonl)

Across normal, delayed and duplicate runs, all 60 draft contents and review keys stayed stable. A single-process dictionary collapsed 180 simulated proposals to 60 keys. The scorecard includes local p95 wall time, including graph compilation per case. It measures neither hosted inference latency nor network time. The synthetic corpus contains two policy families with authored rules. Results from these cases do not estimate LLM accuracy or outcomes on real disputes.

### Separate revision challenge

The [32-case fixture](https://github.com/Karan240997/dispute-evidence-agent/blob/6aa186b9bd0f37bf2624d6f7be47a2a0345da883/data/decision_challenge.json) was frozen before its evaluator. Four groups of eight cases cover corrected amounts, changed policies, missing evidence and tenant collisions. The graph supported **18/18 answerable drafts**, gave the exact abstention reason on **14/14 required abstentions**, and matched **54/54 emitted citations**. Four paired database checks also verified eight tenant-specific saved drafts. These counts have a different denominator from the original 60 cases. [Per-category counts and case outcomes](docs/evidence/decision-challenge.json) · [Evaluator](evaluate_decisions.py)

## Reproduce the checks

Run both commands from the repository root.

```sh
make verify
.venv/bin/python evaluate_decisions.py
```

`make verify` runs the unit suite and writes `local-output/scorecard.json` and `local-output/disagreements.jsonl`. The fixture checksum and outcome counts can be compared directly. Measured latency and machine metadata vary. To choose an output directory, run `.venv/bin/python evaluate.py --out PATH`. The second command replays the 32-case challenge without a database.

| Inspect or reproduce | Source |
| --- | --- |
| Eight development cases and the frozen 60-case inputs, labels and policies | [Development cases](data/dev_cases.json), [held-out cases](data/heldout_cases.json), [separate gold](data/heldout_gold.json), [policy corpus](data/policy_corpus.json), [fixture generator](generate_fixtures.py) |
| Minimum release checks | [Evaluator](evaluate.py) requires at least 36/40 supported, 18/20 correct abstentions, stable drafts and keys on all 60 cases, and 60 unique proposals. The scorecard above reports observed counts. |
| Python 3.12 and PostgreSQL 16 checks on pushes and pull requests | [Workflow](.github/workflows/ci.yml), [Actions runs](https://github.com/Karan240997/dispute-evidence-agent/actions/workflows/ci.yml). CI runs unit and database checks, replays fault drills, reruns the evaluator and regenerates the synthetic fixtures to detect drift. |
| Persist a synthetic review, compare revisions or acknowledge an exact trace | [PostgreSQL walkthrough and raw drill results](docs/reviewer-handoff.md) |

The browser desk is read-only. A separate worker can persist a review proposal or receipt to a disposable database. A pilot with real cases would require an independent policy and case set, reviewer disagreement measurements, organizational access controls, and production retention and audit policies.

The [correction recovery walkthrough](docs/reviewer-handoff.md#replay-out-of-order-corrections) exercises durable redelivery, bounded polling and once-per-correction orphan escalation.

### Recover an escalation notification after a worker exits

With a disposable PostgreSQL 16 database configured through `REVIEW_DATABASE_URL`, run
`python notification_drill.py`. The worker sends one historical escalation to a local SQLite
receiver and exits before acknowledging PostgreSQL. Two replacement workers race to finish
the delivery. The drill checks the receiver and source independently, then delivers the same
child ID for a second tenant. [Expected output](docs/evidence/notification-replay.json)

To deliver a bounded batch for your configured synthetic desk, initialize the inbox with
`python correction_inbox.py init`, then run
`python notification_worker.py --receiver receiver.sqlite --case case-001 --limit 25`.
All workers for that destination must share and retain the same receiver database.
The source row stays locked during a send. A failed send leaves the acknowledgment pending.
The receiver commits the tenant, case and correction key independently, so replay after a
lost acknowledgment returns the original effect. The event records that an escalation
occurred, even if its parent has since arrived. This simulator measures local durable
delivery. External paging requires a provider with a matching idempotency contract.

### Deliver healthy notifications during a receiver outage

Run `python correction_inbox.py init` to migrate existing receipts. An operating-system
or SQLite operational error during a send records one failure on the scoped correction.
After the first two failures, PostgreSQL schedules eligibility in 30 and 60 seconds.
A third recorded failure suspends automatic delivery for that event. A batch continues
with other eligible events. A process crash before the failure is committed can still
lead to another attempt. Successful redeliveries use the receiver's stable event key.

Run `python notification_worker.py --case case-001 --status` to inspect ready, deferred
and suspended counts and one suspended correction ID. Use the configured synthetic
tenant and case. Suspended events retain their source record for operator investigation.

Run `python notification_outage_drill.py` to reproduce a per-event outage with two
healthy neighbors and a second tenant. The fixture advances due times after verifying
each scheduled delay. It uses a local SQLite receiver and disposable PostgreSQL database.
[Protocol](docs/notification-retry-protocol.md) · [Expected results](docs/evidence/notification-outage.json)

### Redrive a suspended notification after receiver recovery

Run `python correction_inbox.py init` to install the redrive audit table. For a configured
synthetic review desk, inspect the child and its suspension generation. A local operator
can grant one fresh retry budget for that generation after verifying receiver recovery.

```sh
python notification_redrive.py inspect --case case-001 --child blocked
REVIEW_OPERATOR=demo-operator python notification_redrive.py redrive \
  --case case-001 --child blocked --generation 0 --request-id ticket-73 --reason "Receiver recovered"
python notification_worker.py --case case-001 --receiver receiver.sqlite
```

The operation locks the tenant, case and child row, records the request, actor, reason,
generation, previous failure count and timestamp, and resets the active retry budget in
one PostgreSQL transaction. Redelivery uses the original receiver key. A matching request
can be replayed after acknowledgment. A different request for an old generation cannot
reopen a later suspension. Inspect again for the acknowledgment and redrive history.
A retained receiver database and trusted local operator and desk configuration are
assumptions. Production identity enforcement and external provider retries are outside this drill.

Run `python notification_redrive_drill.py` with a disposable PostgreSQL 16 database
to race the operator requests and delivery workers. The fixture starts with suspended
rows seeded at three failures. The outage drill exercises how those failures accumulate.
[Protocol](docs/notification-redrive-protocol.md) · [Expected counts](docs/evidence/notification-redrive.json)

### List suspended notifications in an assigned case

Run `python correction_inbox.py init` to install the lookup index. For a configured desk, start with
`python suspended_notifications.py --case case-001 --limit 25`. Pass the returned
`next_cursor` to the same command using `--cursor` to continue. A null cursor ends
the traversal. Pages contain up to 100 child IDs in bytewise order. Use the existing
redrive inspection command for the current suspension generation before retrying a child.

Each page reads the current committed state. An item redriven between pages disappears
from later results, while a newly suspended item ahead of the cursor can appear.
Restart the scan to discover items first suspended or re-suspended behind the cursor.
The cursor encodes an assignment and position. It is editable, and every page checks
the configured tenant and case independently. It contains no evidence or actor data.

Run `python suspension_page_drill.py` against disposable PostgreSQL to replay a
three-page scan across committed redrives and newly suspended events.
[Protocol](docs/suspension-pagination-protocol.md) · [Expected results](docs/evidence/suspension-pages.json)

### Retain a consistent suspension list

Use `python suspension_snapshot.py --case case-001 --output suspensions.ndjson`
with the same assigned review desk. A read-only PostgreSQL repeatable-read transaction
pins the snapshot before fetching the first batch. Every row contains a child ID
from that case in bytewise order. The first record identifies the tenant, case,
transaction start time and PostgreSQL snapshot. The final record gives the row count.
An empty case produces a header and a zero-count completion record.

The exporter writes to a temporary file alongside the destination and atomically
replaces the destination on success. A reader opening the destination during an
export sees the prior complete file if present. Scope comes from the trusted desk
configuration. Save the resulting file in a location appropriate for that assignment.
The transaction stays open until the scan finishes, and the database snapshot ID
is diagnostic metadata. A current live list can differ as operators redrive events.

Reproduce the comparison on disposable PostgreSQL with `python suspension_snapshot_drill.py`.
A second connection redrives an unread child and inserts a new suspension after the first
batch. The retained set and later live set contain different children despite equal counts.
[Protocol](docs/suspension-snapshot-protocol.md) · [Expected result](docs/evidence/suspension-snapshot.json)

### Compare two retained suspension exports offline

Set the same trusted local `REVIEW_TENANT` and `REVIEW_CASES` used by the review desk.
Pass the earlier file first and the later file second.

```sh
python suspension_delta.py --case case-001 before.ndjson after.ndjson
```

The standard-library CLI works without a database connection. It reports the added and
removed child IDs and the unchanged count only after verifying both files' scope,
strict ID order, completion and counts. An invalid file exits with an error and empty
standard output. Memory grows with the number of changed IDs. The files and operator
assignment are trusted local inputs. The comparison establishes membership changes;
it cannot determine who retried a child or authenticate an edited file.

Run `python suspension_delta_benchmark.py` to compare two 20,000-ID synthetic exports
five times and validate every changed ID. [Frozen protocol](docs/suspension-delta-protocol.md)

For a high-churn queue, add `--output report.json` to the same command. The file mode
writes changed IDs incrementally and produces the same JSON fields and array order.
It validates both inputs and closes its files before atomically replacing the destination.
The previous report remains visible to readers until the new one is complete. Input
paths and aliases are rejected as destinations.

File mode uses memory for the largest input record and fixed I/O buffers. Allow local
disk space for the staged report and a spool of removed IDs in the destination directory.
The ordinary stdout mode keeps changed IDs in memory. The atomic rename assumes a local
filesystem with rename semantics. A hard process kill can leave a private staging file.
Power-loss durability requires additional filesystem guarantees.

Run `python suspension_publication_benchmark.py` on Linux to reproduce the three paired
workloads and see every peak RSS and elapsed-time measurement.
[Frozen protocol](docs/atomic-suspension-report-protocol.md)

With 50,000 disjoint IDs per file, the file mode reported 50,000 additions and
50,000 removals. Across three local Linux trials, median peak process RSS fell from
19,832 to 11,452 KiB and median elapsed time increased from 558 to 603 ms. At zero
churn the corresponding RSS medians were 11,216 and 11,272 KiB. The measurements
include interpreter startup and report I/O, and exclude filesystem cache and temporary
disk space. [All samples at zero, half and full churn](docs/evidence/atomic-suspension-report.json)

### Limit temporary storage for a comparison

Choose a per-publication budget with `--max-staging-bytes`. The limit covers the
combined logical UTF-8 bytes of the staged report and the removal spool. A write
that would exceed it stops the publication. A successful retry can use a larger limit.

```sh
python suspension_delta.py --case case-001 --output report.json \
  --max-staging-bytes 2250119 before.ndjson after.ndjson
```

Across 50,000 fixed-width synthetic IDs per input, measured peak logical staging
was 118 bytes at zero changes, 1,125,123 bytes at half replacement, and 2,250,119
bytes at full replacement. At full replacement the final JSON used 1,500,120 bytes
and the simultaneously open removal spool used 749,999. In each trial the exact
limit reproduced the report. A limit one byte lower preserved the prior file and inode.

The budget applies independently to each process and does not reserve disk space.
Allow for file allocation units, metadata, concurrent jobs, inputs and the previous
destination separately. Filesystems may still reject a write before the logical limit.
Linux regressions direct selected writes to `/dev/full` to check cleanup and retry
after ENOSPC in the addition, removal and spool-copy phases.

Run `python staging_budget_drill.py` to replay all nine budget attempts.
[Protocol](docs/staging-budget-protocol.md) · [Measured byte counts](docs/evidence/staging-budget.json)

### Recover abandoned comparison stages

On a trusted local Linux filesystem, run the recovery command with the same output
path and operator assignment as the publisher. It reports the number and logical
bytes of stages reclaimed and the number held by active writers.

```sh
python suspension_stages.py --case case-001 --output report.json
```

Managed names begin with the reserved `.delta-v1-` prefix. Each stage name binds
the tenant, case and destination basename. The publisher holds an advisory file
lock from creation through replacement. A short directory lock coordinates setup
with recovery. After a process dies, the kernel releases its file lock. A sweep
checks the inode and link count before removing an unlocked stage. Older unscoped
stages, other assignments and other output names stay outside the sweep.

Use a dedicated operator-controlled directory. The naming convention is cooperative
and files must be created by trusted publishers. Processes must share filesystem
flock and rename semantics. Concurrent successful publishers still use last rename
wins. Platforms without flock can publish with legacy stage names. Recovery covers
process exit on one host. Machine power loss and distributed filesystems are untested.

Run `python stage_recovery_drill.py --timing` for three two-process SIGKILL drills.
[Frozen protocol](docs/stage-recovery-protocol.md) · [Expected results](docs/evidence/stage-recovery.json)

### Recover in bounded scan batches

`python suspension_stages.py --case case-001 --output report.json --batch-size 64 --show-batches`
streams a JSON line per batch. Each counts **all** directory entries returned by the
iterator, including unrelated names. Both CLI modes finish the entire pass. Omitting
`--show-batches` preserves the aggregate output. A new CLI invocation starts at
the beginning. To process one batch per scheduler tick in the same process, keep
the generator open and call `next` on that same generator each tick.

```python
from contextlib import closing
from pathlib import Path
from suspension_stages import recovery_batches

with closing(recovery_batches(Path("report.json"), "demo", "case-001", 64)) as batches:
    first = next(batches, None)
    # Resume this same iterator on later ticks until next(batches, None) returns None.
```

No directory lock is held while traversing unrelated names, while yielding, or
between calls. Recovery locks the directory around one matching stage inspection
at a time. A stable full pass still visits every entry, uses one open directory
iterator and has linear total work. The batch size bounds application entries per
step. The kernel can buffer directory blocks, lock waits can delay a step, and
the scan has no wall-time deadline. Directory changes can shift which names are
visible during a pass. Repeat a full pass after writers settle to collect leftovers.

Across three local runs with 12,000 unrelated files, a second publisher acquired
its stage before each pass ended. All nine orphan stages were reclaimed in 188
batches per run. Run `python recovery_scan_drill.py` to replay.
[Protocol](docs/batched-recovery-protocol.md) · [Raw startup and scan times](docs/evidence/batched-recovery-scan.json)

### Recover by tenant, case and report during migration

For a new publisher, select `--stage-layout scoped` with `--output`. Its named
stage lives in a private directory beside the destination, identified by a digest
of the tenant, case and report basename. The lock, byte budget and atomic rename
still protect the report. Shared staging is the default for existing writers.

```sh
python suspension_delta.py --case case-001 --output report.json --stage-layout scoped before.ndjson after.ndjson
python suspension_stages.py --case case-001 --output report.json --layout both
python suspension_stages.py --case case-001 --output report.json --layout scoped --show-batches
```

Use the updated recovery command in its default `both` mode while shared writers
or orphaned shared files may still exist. It inspects the dedicated folder and
also traverses the parent. Scoped-only recovery bounds the traversal to the selected
folder. Shared-only recovery and older recovery binaries inspect the parent.
A mixed fleet therefore needs an updated sweeper to collect scoped stages.

The trusted local directory must be private to its owner and on the destination
filesystem. Recovery of a missing scoped directory returns zero without creating
one. A publisher creates it on first use and leaves it in place so concurrent
writers and scans continue to lock the same directory inode. Empty directory
retention and a directory per active assignment have a metadata cost.

With 12,000 unrelated files, one live stage and nine abandoned stages per layout,
three paired local trials examined 12,011 entries in 188 shared batches versus
10 entries in one scoped batch. Each pass reclaimed all nine orphans and preserved
the live writer's lease. Run `python scoped_layout_drill.py` to reproduce the
comparison. [Protocol](docs/scoped-stage-layout-protocol.md) · [All six observations](docs/evidence/scoped-stage-layout.json)

### Retire an idle scoped staging directory

`python suspension_stages.py --case case-001 --output report.json --retire-empty`
returns `retired`, `nonempty`, or `absent` for the configured tenant, case and report.
The operation uses a nonrecursive directory removal. Active stages, abandoned
stages and unrelated files all prevent removal. Recover abandoned stages first.
A later publication recreates its directory when needed.

Scoped writers now use v3 names. The parent directory inode provides a stable lock
for stage setup, candidate recovery and retirement. An open recovery iterator pins
its directory and checks its identity before touching a candidate after a pause.
Keep the trusted output parent in place while workers operate. Upgraded recovery
reads both v2 and v3 in scoped mode. Retirement applies exclusively to v3.
A pre-upgrade v2 worker can be paused with only its old directory descriptor open.
Leaving that directory in place preserves its lock. Use upgraded sweepers before
deploying v3 writers. Concurrent setup for different v3 scopes in the same parent
briefly shares its lock.

Three local trials held eight active leases across 256 assignments. The first pass
retired 248 directories and preserved eight. A second retired the remaining eight
after release. On this filesystem the directory stat block counts were zero, so the
experiment measures directory-count reduction only. Run `python retire_scope_drill.py`
to reproduce. [Frozen protocol](docs/retire-scope-protocol.md) · [All measurements](docs/evidence/scope-retirement.json)

### Measure parent-lock contention

Run `python parent_contention_drill.py` on Linux to exercise scoped publication
and retirement in one output parent. The full matrix uses 1, 4 and 8 publisher
processes, 1 and 16 report scopes, and 96 publications per cell. Each paired
retirement run adds a separate process making 96 retirement attempts. A barrier
synchronizes each round. The benchmark verifies each installed report through
an open descriptor across rename, checks final destinations and checks for
abandoned stages. Use `--smoke` for one 4-publisher, 16-scope pair.

These are medians of three trial-level p95 publisher waits for the parent flock
call, in microseconds. Each individual p95 uses 96 observations.

| Publishers | Scopes | Publish alone | With retirement |
|---:|---:|---:|---:|
| 1 | 1 | 1.082 | 36.305 |
| 1 | 16 | 0.861 | 45.058 |
| 4 | 1 | 417.511 | 425.443 |
| 4 | 16 | 349.528 | 511.069 |
| 8 | 1 | 1,581.800 | 1,996.737 |
| 8 | 16 | 1,427.026 | 1,262.889 |

All 3,456 synthetic publications verified. Increasing the publisher count raised
tail waits in every matched series. Retirement's effect varied by cell. Scope
directories under one parent still share the lock. The timer includes syscall
and scheduling time. Tiny files, synchronized arrivals and local cache behavior
limit generalization. Full publisher spans include verification and between-round
waiting. [Frozen protocol](docs/parent-contention-protocol.md) · [All 36 cell results](docs/evidence/parent-contention.json)

### Compare fixed output parents with a hot report

Run `python parent_routing_drill.py` on Linux for three paired trials of a fixed
SHA-256 assignment route. The benchmark maps each tenant, case and report basename
to one of four stable output parents and compares it with a single parent. Eight
writers publish 96 reports per run. The even workload sends six publications to
each of 16 report names. The concentrated workload sends 72 to a single name.
In the retirement arm one additional process makes 96 attempts on the same schedule.

| Workload | Retirement | One parent p95 µs | Four parents p95 µs | Busiest of four |
|---|---|---:|---:|---:|
| Even | Off | 958.636 | 475.287 | 36/96 |
| Even | On | 1,582.154 | 423.961 | 36/96 |
| Concentrated | Off | 1,465.120 | 1,290.069 | 77/96 |
| Concentrated | On | 1,681.662 | 1,275.539 | 77/96 |

All 2,304 installed reports verified. Each displayed wait is the median of three
trial-level p95s for the publisher's parent flock call. The hot report must
stay on one parent to preserve its write and recovery path. Its bucket also
received five cold publications. These local synchronized rounds exclude route
construction and process startup. Changing the parent count can move report
paths and would require a migration for existing workers and recovery tools.
Routing in this experiment is confined to the benchmark.
[Protocol](docs/parent-routing-protocol.md) · [All 24 observations](docs/evidence/parent-routing.json)

### Migrate a report route with an older publisher still active

Run `python route_migration_drill.py` to replay six local migrations. Each starts
with an installed version 1 report and a real CLI writer paused after acquiring
its stage. A second writer installs a different report on version 2. Readers switch
after activation. When the earlier writer finishes, its late report remains
available by explicit version. All six trials kept the version 2 report selected.

The experiment uses a trusted, private root for one tenant and case and a single
basename per report. Version 1 uses `parent-0/NAME`. Version 2 uses
`routes-v2/parent-N/NAME`, with N derived from the assignment digest modulo four.
Even an assignment still landing in bucket zero gets a distinct destination.
The demo API is `ReportRoute(root, tenant, case, name)` in `route_migration.py`.

1. Publish to the explicit destination returned by `path("v2")` while readers
   continue to use `lookup()`. Provision each destination parent before publishing.
2. Call `activate()` to read and validate the prepared v2 report and atomically
   install a one-way marker. Each lookup selects a version once. A read that
   started before activation can still return v1. Missing or invalid selected
   reports surface as errors. Repeated activation is idempotent with a valid v2 report.
3. Use `lookup("v1")` for late completions. Call `recover(version)` and
   `retire(version)` for each provisioned version. Retirement applies to empty
   stage directories. Installed reports remain available.

This is a local migration demonstration. A late v1 publication can carry data
absent from v2 and requires reconciliation before discarding historical output.
Lookup loads a complete report in memory. Activation assumes cooperative writers
and a stable local filesystem. Distributed cutover, power-loss durability and
automatic merging of late results remain unmeasured.
[Protocol](docs/route-migration-protocol.md) · [Six migration outcomes and timings](docs/evidence/route-migration.json)

### Reconcile an earlier publisher's late report

After activating v2, use `preview(route)` from `late_review.py` to obtain the
SHA-256 digests of the exact late and active report bytes. Both documents must
pass the existing case, tenant and report validation. After examining that pair,
call `acknowledge(route, pair, analyst, "retain")` to preserve the disagreement,
or choose `"archive-copy"` to authorize an exact copy of the late bytes.
Call `archive_copy(route, pair, analyst)` for the latter decision. The API checks
both digests again. An SQLite transaction binds the first decision and analyst
to the route and digest pair. An identical acknowledgment or copy can be retried.
Competing decisions fail. The original route files stay available for readers.

Run `python late_review_drill.py` to race eight acknowledgments, followed by
eight archival attempts, at two report sizes. The [local measurements](docs/evidence/late-review.json)
include both batches and worker startup. The archive preserves the observed
pair's late bytes even if another publisher later replaces the file. The two
versions are read independently. The experiment assumes a trusted analyst
identity, a private local root per assignment and atomic report publication.
It measures process-local threaded callers using independent database connections.

### Restore a reviewed late report offline

Keep the tenant, case, report name, and both approved report digests from the
review. Given that evidence and the SQLite archive, restore the late version to
a fresh file in a trusted directory outside the review root. Both live report
paths may be gone. The restorer opens the database read-only, selects the exact
approved pair, checks the late checksum and validates the report's tenant, case,
and changed IDs before publishing the complete file with a no-overwrite link.

```sh
python archive_restore.py restore "$OUT" --root "$ROOT" --tenant "$TENANT" --case "$CASE" --name "$REPORT" --late "$LATE" --active "$ACTIVE"
python archive_restore.py verify "$OUT" --tenant "$TENANT" --case "$CASE" --name "$REPORT" --late "$LATE"
python archive_restore_drill.py
```

Offline verification needs only the restored report and separately retained
expected digest and assignment. The report encodes tenant and case. Its logical
name and active counterpart select the archive record during restore.
Concurrent restorers accept an existing matching file, and a conflicting output
is preserved. The [local drill](docs/evidence/archive-restore.json) removes both
live report versions before restoration and removes the database before the
final file check. Each timing covers a batch of eight threaded restores on one
host. The drill assumes trusted paths, a trusted archive and trusted reference
digests, a local filesystem supporting hard links, and enough memory for one
complete report per reader. Power loss and crash recovery
are outside this concurrent restore measurement.

### Recover an interrupted offline restore

On Linux the restorer leases a private staging file scoped to the destination,
tenant, case and report. The no-overwrite publication link installs the complete
file before the staging name is removed. An operator can recover abandoned
stages without reading the archive or either live report:

```sh
python archive_restore.py recover "$OUT" --root "$ROOT" --tenant "$TENANT" --case "$CASE" --name "$REPORT"
python archive_restore_crash_drill.py
```

Recovery skips a writer holding its lease. An abandoned stage linked to the
published output can be unlinked through its staging name while the output
remains readable. A second link to an unrelated file prevents reclamation.
The returned byte count measures logical stage size. The published hard link
retains its storage. Recovery applies to new leased stages. Earlier unscoped
temporary files cannot be attributed to an assignment and require
operator inspection. The protocols assume trusted directories and cooperative
local POSIX writers. The portable temporary-file fallback lacks lease recovery.
The [experiment protocol](docs/archive-restore-recovery.md) and
[four timed process kills](docs/evidence/archive-restore-crash.json) cover
process failure on one host. Machine power failure and distributed storage
remain unmeasured.

### Retire verified offline restore directories

Feed one trusted JSON assignment per line to the maintenance command. Each
assignment identifies an expected published file, review root, tenant, case,
report name, and the separately retained digest of the late report.

```sh
python restore_maintenance.py --batch-size 7 < offline-assignments.jsonl
python restore_maintenance_drill.py
```

For example, an inventory entry has the form
`{"destination":"/offline/report.json","root":"/reviews/a","tenant":"demo","case":"case-1","name":"report","late":"<expected SHA-256>"}`.
Each batch counts verified empty directories retired, verified directories
already absent, nonempty directories retained, and missing or invalid outputs.
The scanner checks only the listed assignments. The parent lock serializes
retirement with initialization of a new stage. The installed evidence file is
never removed. Call `retire_batch(iterator, limit)` to process one bounded
group and resume the same iterator later. The command streams successive
groups until EOF. Each verification reads a whole output; batch size limits
assignment count only. Unreadable paths and malformed inventory abort the pass.
Revisiting prior assignments is safe under the cooperative single-host writer
and trusted path assumptions. An omitted assignment needs a later inventory.
[Experiment protocol](docs/restore-maintenance.md) · [Local results](docs/evidence/restore-maintenance.json)

### Resume an interrupted maintenance pass

Save the absolute-path assignment inventory as JSONL and retain its SHA-256
digest separately. Run one bounded batch per call:

```sh
python maintenance_cursor.py assignments.jsonl "$INVENTORY_PIN" cursor.sqlite --limit 4
python maintenance_cursor_drill.py
```

Reuse the cursor until the command returns `complete: true`. Each invocation
loads and verifies the full inventory before seeking to the committed byte
offset. A SQLite write transaction serializes callers sharing the cursor.
After process failure, a batch whose cursor update did not commit runs again;
a previously retired directory is then counted as absent. The cumulative
examined count records committed assignment positions. Batch outcome counts
describe the current call. Use a separate cursor file for a new pass.

The drill uses trusted local files and cooperative writers. Inventory hashing
and memory use scale with the full file size. The limit bounds the number of
assignments visited, and each verification reads the full report. Process
termination is covered; host power loss and network filesystems are untested.
[Protocol](docs/maintenance-cursor.md) · [Recovery measurements](docs/evidence/maintenance-cursor.json)

### Compare inventory restart costs

Add `--snapshot` to the maintenance cursor command to verify the JSONL pin
once and store the rows in the cursor database. The initial import and first
cursor update commit together. Later calls use the byte-offset index and
check the source file's device, inode, size and change timestamps. A replaced
file, even one with identical contents, requires a full-verification call or
a fresh snapshot database. Both modes use the same cursor and batch receipts.
Keep the SQLite database on trusted local storage and the source inventory
immutable. Metadata checks detect ordinary file replacement or modification.
They do not authenticate database contents.

Run `python inventory_snapshot_drill.py` to compare the first call, eight
resumed calls and local database sizes for two inventories of missing outputs.
A fresh temporary path gives each generated inventory its own pin. Separate
regressions exercise real restored outputs and forced termination.
[Protocol](docs/inventory-snapshot-protocol.md) · [Raw timings](docs/evidence/inventory-snapshot.json)

### Does indexing pay back over a complete verified sweep?

Run `python full_sweep_drill.py` to compare complete passes after actual
archive restoration, including the initial index build. Each arm starts with
a fresh cursor and a restored staging directory per case. After processing,
the drill rechecks every output against its approved digest and case.

Across two local pairs with 512 assignments and 32 per batch, cumulative
snapshot time stayed ahead from page 10 or page 9 of 16. With eight per batch
it never caught up in either complete sweep. The indexed database used
147,456 bytes versus 8,192 bytes. The crossover is specific to these runs.
[Protocol](docs/full-sweep-protocol.md) · [Per-page measurements](docs/evidence/full-sweep.json)

### How much does the size of each verified report matter?

Run `python report_size_drill.py`. Each sweep verifies 128 approved synthetic
reports, 16 per page. Only the number of changed IDs in each report varies.
The complete inventory stays at 29,110 bytes on the measured host. Each pair
uses a fresh cursor, and both modes return identical receipts. The verifier
checks every report again outside the timed section.

| Changed IDs per report | Report bytes across 128 cases | Median full-read sweep | Median indexed sweep |
| ---: | ---: | ---: | ---: |
| 8 | 29,074 | 32.32 ms | 25.94 ms |
| 256 | 442,002 | 37.30 ms | 43.76 ms |
| 2,048 | 3,424,018 | 141.50 ms | 157.58 ms |

Each median summarizes four sweeps per mode. In the largest case the indexed
mode finished faster in two pairs and slower in two. Cache state and concurrent
host load were uncontrolled. Both modes read and validate every output.
[Protocol](docs/report-size-protocol.md) · [Paired timings and fixture pins](docs/evidence/report-size.json)

### Where does verification spend time as reports grow?

Run `python sweep_profile_drill.py` to compare plain and profiled sweeps on the
same restored files. Each sweep processes 128 assignments in eight pages. The
profile attributes reads, digest and case validation, and directory retirement
to their direct calls from the assignment verifier. The remaining two categories
cover other assignment work and time outside that verifier, including cursor
and inventory handling.

Across four instrumented sweeps per fixture, validation took 10.4–10.9% of
profiled cursor-call time at eight changed IDs per report and 81.7–82.1% at
2,048 IDs. Instrumentation stretched elapsed sweep time to 2.17–2.82 times the
paired plain run on this host. Use the plain durations for elapsed time and
the profiles to choose what to investigate. Cache state was uncontrolled.
[Protocol](docs/sweep-profile-protocol.md) · [Raw profiles and paired timings](docs/evidence/sweep-profile.json)

### Which checks take time once a report is in memory?

Run `python validation_phases_drill.py`. The drill compares ordinary and
separately timed verification using the same bytes and independently retained
pins for 128 approved reports per fixture. It excludes file I/O, cursor work
and staging cleanup. Both paths reject a wrong digest, duplicate JSON field,
wrong case and invalid count for the same reasons.

At 2,048 changed IDs per report, semantic checks accounted for 76.7–78.9%
of the three measured phases across four passes. Median phase times per
128 reports were 3.61 ms for the digest, 13.37 ms for UTF-8/JSON decoding
and 58.40 ms for semantic validation. The median ordinary pass was 73.13 ms.
These are separate medians from a local shared host. The measurements point
to ID validation as a candidate for a controlled optimization experiment.
[Protocol](docs/validation-phases-protocol.md) · [Raw measurements](docs/evidence/validation-phases.json)

### Validate changed IDs in one pass

The ordinary report reader now checks ID type, strict ordering and UTF-8 validity
in one traversal of each changed-ID list. The regression compares results and
exception arguments with the previous reader on 4,760 synthetic list inputs,
including duplicate IDs, invalid Unicode, mixed types and cross-list overlap.

Run `python changed_id_drill.py` to time semantic validation of 128 already
decoded reports. Across eight paired passes on one local Python 3.12 host, the
median at 2,048 changed IDs per report fell from 69.10 ms to 29.57 ms. At eight
IDs it fell from 0.348 ms to 0.154 ms. Database access, file reads and JSON
decoding are outside this measurement.
[Protocol](docs/changed-id-protocol.md) · [Raw timings](docs/evidence/changed-id.json)

### How much validation time is saved in a complete cursor sweep?

Run `python paired_report_sweep.py` to compare the previous and current validators
through ordinary file reads, per-page SQLite transactions and directory retirement.
Each arm of four alternating pairs processes 128 identical synthetic reports in
pages of 16, starting with a fresh cursor. Every pair produced matching page
receipts and verified every restored output.

| Changed IDs per report | Previous median | Single-pass median | Pairs faster with single pass |
| ---: | ---: | ---: | ---: |
| 8 | 37.03 ms | 41.39 ms | 1/4 |
| 2,048 | 163.94 ms | 90.43 ms | 4/4 |

Times sum the eight cursor calls. Setup and independent output verification
are outside timing. Both arms use the same per-page validator-selection wrapper.
The smaller reports showed mixed results on this shared local host.
[Experiment protocol](docs/paired-report-sweep.md) · [Page timings and receipts](docs/evidence/paired-report-sweep.json)

### Sweep the same mixed inventory in two page orders

Run `python mixed_report_sweep.py`. The fixture has 64 reports with eight
changed IDs and 64 with 2,048. Interleaving puts eight large reports on each
16-report page. Clustering puts all large reports on the last four pages.
Each validator reads the same restored files and starts with a fresh SQLite
cursor. The two validators returned identical receipts in all eight pairs.

| Inventory order | Previous median sweep | Single-pass median sweep | Faster pairs for single pass |
| --- | ---: | ---: | ---: |
| Interleaved | 98.32 ms | 65.95 ms | 3/4 |
| Clustered | 112.56 ms | 73.18 ms | 3/4 |

Each sweep includes inventory and report reads, cursor transactions and stage
retirement. File restoration and independent verification are outside timing.
This four-block local run used a shared host and uncontrolled filesystem caches.
[Protocol](docs/mixed-report-pages.md) · [Per-page times and inventory pins](docs/evidence/mixed-report-sweep.json)

### Limit report bytes per cursor call

Pass `--report-byte-budget 65536` to `maintenance_cursor.py` in either
ordinary or snapshot mode. The reader applies the assignment-count limit as
well. If adding a report would exceed the byte budget, the cursor leaves
that assignment for the next call. An oversized first report proceeds alone.
The receipt includes the admitted regular-file sizes in `admitted_report_bytes`.
The budget assumes stable restored files and excludes inventory and SQLite I/O.

Run `python report_byte_drill.py` to compare both readers on the same clustered
65-report fixture. With a 16-assignment limit, count-only pagination needed
five calls and admitted up to 428,000 bytes on a multi-report page. Adding
a 64 KiB budget took 19 calls and reduced that maximum to 53,500 bytes.
The 213,119-byte report completed alone. All eight sweeps retired and
independently verified all 65 reports.
[Protocol](docs/report-byte-budget.md) · [Sizes, offsets and timings](docs/evidence/report-byte-budget.json)

### Recover a deferred cursor page with competing callers

Run `python deferred_cursor_drill.py` on a POSIX host. A first worker
retires two reports and defers a larger third report. Two independent
workers enter the same SQLite cursor's write path with 1 KiB and 64 KiB
budgets. The drill kills the first worker on either side of commit, before
it can return its receipt, and records how each surviving page advances.

In 12 trials across ordinary and snapshot cursors, every pre-commit kill
led to two repeated retirement checks that found the directories already
absent. Every post-commit kill led to zero repeats. Both callers reached the
inventory boundary in every trial. All 144 restored report outputs verified.
These are process-death tests on a trusted local filesystem.
[Protocol](docs/deferred-cursor-crash.md) · [Per-worker receipts and timings](docs/evidence/deferred-cursor.json)

### Retry a busy maintenance cursor

Use `--lock-timeout-ms 50` to limit SQLite's lock wait or `0` to return
immediately on contention. The default is 30 seconds. On a busy response,
retry with the same inventory, pin and state file. The retry may change
`--report-byte-budget`. Each call reads the last committed offset after it
acquires the write lock.

Run `python cursor_lock_retry_drill.py`. Across 12 local trials with an
independent writer holding the lock, every refused call preserved the cursor
and restore directories. On retry with a 1 KiB budget, the next 26,749-byte
report advanced alone each time. All 54 synthetic outputs verified. With a
50 ms lock wait, whole-call duration ranged from 51.18 to 85.41 ms on the
test host. Read and scheduling time contribute to that duration.
[Protocol](docs/cursor-lock-retry.md) · [Receipts and timings](docs/evidence/cursor-lock-retry.json)

### Resume after a competing writer advances the inventory

Run `python cursor_backoff_drill.py` to exercise a writer committing while
another caller backs off after SQLITE_BUSY. Six partial-progress trials
resumed at the next unprocessed assignment and admitted its 26,749-byte
report alone under a 1 KiB budget. In six other trials the intervening writer
finished the inventory and the retry examined zero assignments. The two
reader modes verified all 60 restored outputs without repeated retirements.
[Protocol](docs/cursor-backoff.md) · [Per-call receipts and timings](docs/evidence/cursor-backoff.json)
