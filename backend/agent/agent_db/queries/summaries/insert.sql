-- Persist one generated summary for a session.
INSERT INTO session_summaries
(session_id, turn_number, content, prompt_tokens, completion_tokens,
 total_tokens, total_time, model, provider, cost_input, cost_output,
 cost_total, created_at)
VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?);
