-- User-managed credentials. Values are encrypted and never returned to the UI.
CREATE TABLE IF NOT EXISTS secrets (
    name TEXT PRIMARY KEY,  -- credential name, never secret material
    value_encrypted TEXT NOT NULL,  -- Fernet-encrypted secret value
    updated_at TEXT NOT NULL  -- time the secret was saved
);
