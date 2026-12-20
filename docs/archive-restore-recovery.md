# Interrupted offline restore protocol

Use the existing synthetic archive fixture for tenant demo and case case-1.
Generate both report versions with 16 or 4,096 IDs, acknowledge the pair and
archive the late bytes. Start a child process restoring into an offline folder.
Suspend that process immediately before or immediately after its no-overwrite
publication link. While it is suspended, run recovery and require the writer's
stage to survive. Kill the writer with SIGKILL, join it, and run recovery again.
Before publication an offline file must be absent. After publication it must
already contain the approved bytes. Recover exactly one orphan in each arm,
retry publication, and verify the reviewed digest, case and tenant.
Measure orphan cleanup wall time separately from fixture setup and process start.
These are single-host process-interruption tests on a cooperative local filesystem.
