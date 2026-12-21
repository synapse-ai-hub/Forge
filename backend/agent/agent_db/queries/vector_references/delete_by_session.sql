-- Delete the reference rows of the indexed turn chunks of one session.
-- agent_conversations chunk ids are "{session_id}__turn_{turn}" and
-- "{session_id}__turn_{turn}_c{chunk}"; the pattern is built in Python with
-- the session id escaped for LIKE (ESCAPE '\').
DELETE FROM vector_references
WHERE collection = ?
  AND chunk_id LIKE ? ESCAPE '\';
