-- Upsert the single router-config row (id = 1).
INSERT INTO router_config (id, agentes, tools, skills, rag, templates, updated_at)
VALUES (1, ?, ?, ?, ?, ?, ?)
ON CONFLICT(id) DO UPDATE SET
    agentes = excluded.agentes,
    tools = excluded.tools,
    skills = excluded.skills,
    rag = excluded.rag,
    templates = excluded.templates,
    updated_at = excluded.updated_at;
