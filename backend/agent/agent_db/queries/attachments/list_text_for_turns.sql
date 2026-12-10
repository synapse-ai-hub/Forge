SELECT turn_number, file_name, content, transcription, mime_type
FROM attachments
WHERE session_id = ?
  AND turn_number IN ({turn_placeholders})
  AND (
    mime_type IS NULL
    OR LOWER(COALESCE(mime_type, '')) LIKE 'text/%'
    OR LOWER(COALESCE(mime_type, '')) = 'application/pdf'
    OR LOWER(COALESCE(file_name, '')) LIKE '%.pdf'
    OR LOWER(COALESCE(file_name, '')) LIKE '%.txt'
    OR LOWER(COALESCE(file_name, '')) LIKE '%.md'
    OR LOWER(COALESCE(file_name, '')) LIKE '%.docx'
    OR LOWER(COALESCE(file_name, '')) LIKE '%.doc'
  )
ORDER BY turn_number, id;
