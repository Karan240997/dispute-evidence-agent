# SQLite cursor admission timeout and retry

Freeze this protocol before collecting timings. Use a trusted temporary local filesystem, independent SQLite connections, synthetic restored reports, and both ordinary and snapshot cursor readers. Repeat each of the four combinations three times. Start either at a new cursor or immediately after one committed assignment. The remaining inventory contains reports with 2,048, 8, 8 and 2,048 changed IDs in that order.

1. Hold BEGIN IMMEDIATE on a separate connection, then call the ordinary maintenance entry point with a 50 ms lock wait, a 64 KiB report budget and a limit of 16. Require SQLITE_BUSY and record the observed call duration. No timing threshold determines correctness.
2. Compare all cursor data and the restore-directory inventory immediately before and after the attempt. Require exact equality. Release the idle holder.
3. Retry with a 1 KiB budget. Require the oversized first remaining report to advance alone. Reconcile each receipt's next byte, examined count and admitted bytes with the inventory. Require each remaining assignment to retire once and every restored report to verify independently.
4. Repeat at EOF to confirm zero additional work. Publish all receipts, pins and observed timings. The lock wait applies to SQLite acquisition and does not bound hashing, file verification or total call time. These trials measure a single local writer holding its lock without advancing the cursor.

Run from the repository root with Python 3.12 and requirements.lock installed:

    python cursor_lock_retry_drill.py
    python -m unittest discover -s tests -p 'test_cursor_lock_retry.py' -v
