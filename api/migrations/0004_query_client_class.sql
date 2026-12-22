-- Adds the client class label to the search log. Nullable with no default:
-- rows written before this migration, or by an older Worker, keep NULL.
-- The queries table itself predates the migrations directory and is not
-- created here.
ALTER TABLE queries ADD COLUMN client_class TEXT;
