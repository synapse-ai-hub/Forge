-- User-managed environment variables. Values are intentionally visible in the UI.
CREATE TABLE IF NOT EXISTS environment_variables (
    name TEXT PRIMARY KEY,  -- environment variable name
    value TEXT NOT NULL,  -- visible environment variable value
    updated_at TEXT NOT NULL  -- time the variable was saved
);
