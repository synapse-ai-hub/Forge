-- Remove one persisted summary (rollback when a later save step fails).
DELETE FROM session_summaries
WHERE session_id = ? AND turn_number = ?;
