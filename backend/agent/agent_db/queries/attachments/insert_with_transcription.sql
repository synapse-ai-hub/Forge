-- Store an attachment, its binary content, and optional audio transcription.
INSERT INTO attachments (
    session_id, turn_number, file_name, size, content, transcription, mime_type,
    created_at
)
VALUES (?, ?, ?, ?, ?, ?, ?, ?);
