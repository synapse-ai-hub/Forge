-- Update only the text of the summary trace row (manual in-place edit).
UPDATE messages
SET content = ?
WHERE session_id = ? AND role = 'summary' AND turn_number = ?;
