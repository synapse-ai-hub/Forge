-- Sesiones: resumenes de contexto (session_summaries). Cada resumen se ejecuta
-- despues del ultimo turno que cubre (turn_number) y antes del siguiente turno.
-- ? = session_id
SELECT id, turn_number, content, prompt_tokens, completion_tokens, total_tokens,
  total_time, model, provider, cost_input, cost_output, cost_total, created_at
FROM session_summaries
WHERE session_id = ?
ORDER BY turn_number ASC, id ASC;
