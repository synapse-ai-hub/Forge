-- Detail-only row in external_usage (no spend aggregation: the caller
-- already recorded the spend, e.g. an LLM call via _record_spend).
INSERT INTO external_usage
(kind, provider, model, units, prompt_tokens,
 completion_tokens, duration, session_id, turn_number, step, created_at)
VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?);
