SELECT turn_number, file_name, content, transcription, mime_type
FROM attachments
WHERE session_id = ?
  AND turn_number IN ({turn_placeholders})
  AND (
    LOWER(COALESCE(mime_type, '')) LIKE 'image/%'
    OR LOWER(COALESCE(file_name, '')) LIKE '%.png'
    OR LOWER(COALESCE(file_name, '')) LIKE '%.jpg'
    OR LOWER(COALESCE(file_name, '')) LIKE '%.jpeg'
    OR LOWER(COALESCE(file_name, '')) LIKE '%.webp'
    OR LOWER(COALESCE(file_name, '')) LIKE '%.gif'
  )
ORDER BY turn_number, id;
