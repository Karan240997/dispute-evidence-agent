# Retained suspension snapshot experiment

Use a disposable PostgreSQL 16 database and synthetic child IDs. Freeze this protocol before measuring. The operator selects one assigned case and tenant. A read-only repeatable-read transaction fixes membership before the first batch. The NDJSON file records scope, a database timestamp, sorted child IDs, and a final row count. A failed export must leave a previously completed destination intact.

Seed eight suspended children in the selected case and a colliding child ID in a peer tenant. Read three IDs, then let another connection redrive one unread child and add one new child. The retained export must contain exactly the original eight IDs. A fresh export must replace the redriven ID with the added one. Check the scope against the trusted desk, verify the peer is unaffected, and reject an unauthorized case. Require a complete empty export for an assigned case with zero suspensions. Exercise a write interrupted halfway through a file replacement. Run the existing regressions and five fresh-process drills; report median local end-to-end wall time with fixture and startup included.

The test models local operator configuration. The snapshot describes membership at one database observation. Database backups, long-term retention and hosted export performance are outside this experiment.
