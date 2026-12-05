-- Attachment rows of a session (metadata needed to restore media previews).
SELECT id, turn_number, file_name, size, mime_type, transcription FROM attachments
WHERE session_id = ? ORDER BY turn_number, id;
