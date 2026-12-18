-- Remove the summary trace row (rollback when a later save step fails).
DELETE FROM messages
WHERE session_id = ? AND role = 'summary' AND turn_number = ?;
