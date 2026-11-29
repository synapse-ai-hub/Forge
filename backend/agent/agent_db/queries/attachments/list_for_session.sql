-- Attachment rows of a session (id, file name, and size per turn).
SELECT id, turn_number, file_name, size FROM attachments
WHERE session_id = ? ORDER BY turn_number, id;
