-- Sesiones: solo messages (ver messages.sql). Un turno = user/title (step NULL) + pasos del loop.
-- Orden SQLite ASC deja NULLS primero, que es el orden de insercion del turno.
-- ? = session_id
SELECT id, role, content, reasoning, tool_calls, tool_results, status, message,
  prompt_tokens, completion_tokens, total_tokens, total_time, time_to_first_token,
  tool_call_id, tool_name, model, provider, cost_input, cost_output, cost_total,
  turn_number, step, substep, created_at
FROM messages
WHERE session_id = ?
ORDER BY turn_number ASC, step ASC, substep ASC, id ASC;
