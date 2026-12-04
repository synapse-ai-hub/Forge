-- Replace the metadata JSON for one chat session.
UPDATE sessions
   SET metadata = ?
 WHERE session_id = ?;
