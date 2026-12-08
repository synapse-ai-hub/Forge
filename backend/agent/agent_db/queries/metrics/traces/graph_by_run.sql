-- Workflows: solo workflow_runs (ver workflow_runs.sql). Un run_id es su grupo de filas.
-- kind dice que fila es (run|node|tool|decision|judge|output|explain),
-- node_type dice que nodo es (agent|tool|rag|run). Un run nunca toca messages.
-- ? = run_id
SELECT id, run_id, workflow_name, kind, attempt, step, substep, node_id, node_type,
  tool_name, status, source, inputs_json, result, error_text, provider, model,
  prompt_tokens, completion_tokens, total_tokens, total_time,
  cost_input, cost_output, cost_total, started_at, finished_at
FROM workflow_runs
WHERE run_id = ?
ORDER BY step ASC, substep ASC, attempt ASC, id ASC;
