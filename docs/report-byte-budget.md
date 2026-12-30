# Report-byte admission budget

Compare 16-assignment pages with and without a 64 KiB report-size budget.
Use 32 small (8 changed IDs), 32 large (2,048 changed IDs) and one
oversized report (16,384 changed IDs) in a clustered inventory. Run the
ordinary and indexed cursor, with fresh state per sweep, in both arm orders.
Publish per-call admitted report bytes, assignment counts, times and resumable
offsets. Verify every file and identical final retirement totals. A first report
larger than the limit is admitted alone to guarantee progress. Treat the budget
as an admission rule on restored regular-file sizes on a trusted local tree.
Inventory reads, database I/O and concurrent file changes are outside the limit.
