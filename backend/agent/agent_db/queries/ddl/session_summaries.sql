-- Session context summaries: the latest summary of a session replaces the
-- loaded history up to its turn_number. Original messages stay in the
-- messages table for spend, metrics and traces. The summary text can be
-- edited by hand and the summary deleted from the UI (content only; the
-- tokens and cost of the summarization call are never changed).
CREATE TABLE IF NOT EXISTS session_summaries (
    id INTEGER PRIMARY KEY AUTOINCREMENT,  -- internal row id; latest row per session wins
    session_id TEXT NOT NULL,  -- session the summary belongs to
    turn_number INTEGER NOT NULL,  -- last turn covered by the summary
    content TEXT NOT NULL,  -- summary text produced by the model (editable by hand from the UI)
    prompt_tokens INTEGER,  -- input tokens of the summarization call
    completion_tokens INTEGER,  -- output tokens of the summarization call
    total_tokens INTEGER,  -- prompt_tokens + completion_tokens
    total_time REAL,  -- seconds the summarization call took
    model TEXT,  -- model that produced the summary
    provider TEXT,  -- provider of that model
    cost_input REAL,  -- USD cost of the input tokens
    cost_output REAL,  -- USD cost of the output tokens
    cost_total REAL,  -- cost_input + cost_output
    created_at TEXT NOT NULL,  -- local time, ISO format
    FOREIGN KEY (session_id) REFERENCES sessions(session_id) ON DELETE CASCADE
);

CREATE INDEX IF NOT EXISTS idx_session_summaries_session ON session_summaries(session_id, id);
