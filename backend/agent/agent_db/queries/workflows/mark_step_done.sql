-- Commit the result of a node.
UPDATE workflow_run_steps
SET state = 'done', result = ?, result_json = ?, updated_at = ?
WHERE id = ?;
