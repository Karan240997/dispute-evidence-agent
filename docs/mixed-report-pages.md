# Mixed report sizes during restored-report sweeps

Build one inventory of 128 distinct assignments. Alternate 64 small reports
(8 changed IDs) and 64 large reports (2,048 IDs). Compare the same files in
two orders: interleaved (eight large reports per 16-report page) and clustered
(four small-only pages followed by four large-only pages). Preserve report
identity and inventory membership across orderings. Record the pin for each
ordered inventory and an order-independent fingerprint of the report bytes.

Use the full cursor, fresh SQLite state for each arm, four paired blocks per
layout, the historical reference validator and the ordinary reader. Alternate
arm order every block, and balance layout order independently over the four
blocks. Compare every page receipt within a pair and independently verify every
restored file. Retain raw page durations, large-report counts per page, median
total per layout/arm, paired direction, and maximum page duration per sweep.
Measure cursor calls only. Setup and independent post-run verification are
outside timing. Filesystem cache state and neighboring workloads are uncontrolled.
