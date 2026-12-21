-- Global vector reference ids: every document stored in any Chroma
-- collection gets one correlative id here (starting at 1, never 0), used
-- as the citable source_number across all collections so citations never
-- collide between collections. The JSON value carries the minimum
-- metadata needed to retrieve the document.
CREATE TABLE IF NOT EXISTS vector_references (
    id INTEGER PRIMARY KEY AUTOINCREMENT,  -- global reference id; the citable number
    collection TEXT NOT NULL,  -- Chroma collection holding the document
    chunk_id TEXT NOT NULL,  -- Chroma document id inside the collection
    value TEXT NOT NULL,  -- JSON with retrieval metadata (collection, chunk_id)
    created_at TEXT NOT NULL,  -- local time, ISO format
    UNIQUE (collection, chunk_id)
);
