-- Creadores: solo creators (ver creators.sql). Un creator_id es su conversacion.
-- kind dice que creador es (agent|skill|tool|workflow), role dice que paso es
-- (user|assistant|tool|result|call). No se mapea kind a tipo de nodo.
-- ? = creator_id
SELECT id, creator_id, kind, role, content, reasoning, tool_calls, tool_results,
  tool_name, status, message, caller, action, item_name, setup, provider, model,
  prompt_tokens, completion_tokens, total_tokens, total_time, time_to_first_token,
  cost_input, cost_output, cost_total, turn_number, step, substep, tool_call_id, created_at
FROM creators
WHERE creator_id = ?
ORDER BY turn_number ASC, step ASC, substep ASC, id ASC;
