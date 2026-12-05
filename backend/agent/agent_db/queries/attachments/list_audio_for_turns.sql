SELECT turn_number, file_name, content, transcription, mime_type
FROM attachments
WHERE session_id = ?
  AND turn_number IN ({turn_placeholders})
  AND LOWER(COALESCE(mime_type, '')) LIKE 'audio/%'
ORDER BY turn_number, id;
