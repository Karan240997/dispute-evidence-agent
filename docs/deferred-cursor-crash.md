# Competing budgets at a deferred cursor assignment

Prepare 12 immutable synthetic restored reports with changed-ID counts
8, 8, 2048, 8 repeated three times. A first worker's byte budget fits
exactly the first two reports. Stop it after it retires those directories
and before it commits its cursor. Start two independent callers on the same
SQLite cursor with budgets of 1 KiB and 64 KiB. Have both enter the write
transaction path before releasing or killing the first worker.

Compare SIGKILL before commit with SIGKILL after commit but before the caller
receives a receipt, for ordinary and snapshot cursors, three trials per condition.
Record committed page intervals, offset and byte accounting, completion time,
and retirement counts for both contenders. Verify every output independently.
The uncommitted pair should be reexamined as absent, and the committed pair
should be skipped. Require contiguous surviving cursor receipts and no missing
or invalid outputs. Worker scheduling and duration may vary. The faults are
process interruptions on a trusted local filesystem.
