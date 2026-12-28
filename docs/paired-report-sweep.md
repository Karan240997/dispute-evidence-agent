# End-to-end report validator comparison

Use 128 restored synthetic reports per inventory, 8 or 2,048 changed IDs per report,
and eight pages of 16 reports per sweep. Use the ordinary full-inventory cursor.
Both arms use the same restored bytes, inventory, and snapshot of the application
code. Change only ReportRoute.validate between the old reference and the ordinary
single-pass reader. Each arm gets a fresh cursor database and re-established stage
directories. Compare page receipts and reverify every output outside timing.

Run four paired sweeps per fixture in alternating order. Report raw page and total
cursor times, median totals, per-pair ratios and which arm finished faster. Include
SQLite transactions, inventory and report file reads, validation and retirement.
Exclude initial restoration and post-run output checks. Cache and neighboring
workloads are uncontrolled. A result on this host does not establish an SLA.
