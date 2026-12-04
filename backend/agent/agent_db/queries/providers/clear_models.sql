-- Clear selectable models while preserving provider foreign-key references.
UPDATE providers
SET models = '[]', updated_at = ?
WHERE provider = ?;
