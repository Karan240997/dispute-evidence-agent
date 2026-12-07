# Notification retry experiment

Use a disposable PostgreSQL 16 inbox and a local SQLite receiver. In one authorized case, escalate three synthetic children in order. Make the receiver reject the oldest child on every send while accepting the other two. Run the real delivery worker until no event is eligible. Expect one recorded failure, two acknowledgments and no receiver entry for the rejected child. An unrelated tenant with the same child ID must still be deliverable.

Use a fixed budget of three recorded receiver failures. First and second failures defer delivery for 30 and 60 seconds. After the third failure, suspend further automatic sends and retain the historical escalation for operator inspection. Advance the two due times in the fixture and check them against the database clock before advancing. Repeat polling and restart the worker between attempts. Record source failure count, receiver keys, acknowledgments and suspended count. Run the existing crash-after-acceptance regression separately. An unrecorded process exit cannot consume a durable failure credit.

Run the full regression suite and ten fresh-process drills, compare JSON and report wall time including setup and cleanup. The experiment measures a simulated per-event outage. Provider behavior and terminal-error classification remain external.
