# Another writer commits during backoff

Exercise the maintenance entry point in both inventory modes. Precommit a one-assignment prefix. Make one caller receive SQLITE_BUSY while an independent connection holds BEGIN IMMEDIATE. Release the lock and let another caller advance the cursor before the timed-out caller retries with a smaller byte budget. Use a real subprocess and the normal command-line entry point for the advancing writer.

Use five synthetic reports with 8, 8, 2048, 8 and 8 changed IDs. In the partial-progress schedule the intervening writer consumes only the second assignment. In the complete schedule it consumes the entire remainder. Retry with a 1 KiB budget after attempting 64 KiB under contention. Repeat each schedule and mode three times. Check contiguous inventory offsets, exact admitted bytes, one retirement per assignment, each restored digest and zero rechecks of absent directories. In the partial case the oversized report must advance alone. In the complete case the first retry must do zero work.

Publish all receipts, inventory pins and retry durations. The ordering is controlled and timings describe a local synthetic workload. Run with Python 3.12 and requirements.lock installed:

    python cursor_backoff_drill.py
