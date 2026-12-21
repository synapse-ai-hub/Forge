-- Update only the text of a stored summary (manual in-place edit).
-- Spend/usage columns are intentionally untouched: hand-added text is
-- not LLM spend.
UPDATE session_summaries
SET content = ?
WHERE session_id = ? AND turn_number = ?;
