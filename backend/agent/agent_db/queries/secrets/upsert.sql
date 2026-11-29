INSERT INTO secrets (name, value_encrypted, updated_at)
VALUES (?, ?, ?)
ON CONFLICT(name) DO UPDATE SET
    value_encrypted = excluded.value_encrypted,
    updated_at = excluded.updated_at;
