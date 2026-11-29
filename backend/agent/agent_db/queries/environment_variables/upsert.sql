INSERT INTO environment_variables (name, value, updated_at)
VALUES (?, ?, ?)
ON CONFLICT(name) DO UPDATE SET
    value = excluded.value,
    updated_at = excluded.updated_at;
