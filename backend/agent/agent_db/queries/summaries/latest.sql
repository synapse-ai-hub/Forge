-- Latest summary of a session (the one that replaces the loaded history).
SELECT id, session_id, turn_number, content, prompt_tokens,
  completion_tokens, total_tokens, total_time, model, provider,
  cost_input, cost_output, cost_total, created_at
FROM session_summaries
WHERE session_id = ?
ORDER BY id DESC
LIMIT 1;
