-- Distinct workflow runs for filtering (manual and scheduled).
-- One row per run with its first start time for day and hour display.
SELECT run_id, workflow_name, MIN(started_at) AS started_at
FROM workflow_runs WHERE run_id IS NOT NULL
GROUP BY run_id, workflow_name ORDER BY MAX(id) DESC LIMIT 50;
