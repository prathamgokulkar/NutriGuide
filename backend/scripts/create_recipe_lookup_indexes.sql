CREATE EXTENSION IF NOT EXISTS pg_trgm;

CREATE INDEX IF NOT EXISTS ix_recipes_name_trgm
ON recipes
USING gin (name gin_trgm_ops);

ANALYZE recipes;
