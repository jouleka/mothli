-- Undo migration 0061_passage_sets_kept.sql (ADR 0062), for going back to code from before it.
--
-- Run as the migration owner (or the database superuser), with the web and worker containers
-- stopped and no pre-build command running, in one transaction:
--
--   docker compose -f deploy/compose.yaml exec -T db psql -U postgres -d mothli -v ON_ERROR_STOP=1 \
--     --single-transaction -f - < backend/scripts/rollback_0061_passage_sets_kept.sql
--
-- then deploy the older code, whose one-shot migrate service records the schema marker readiness
-- expects. Going back further runs rollback_0060_passage_index.sql after this one.
--
-- What is lost: nothing a reader made, and no set. Only which sets were kept for the catalogue,
-- and which catalogue books the command could not build: every set becomes an ordinary set
-- again, and from the next daily purge on one nobody holds is marked and erased 30 days later,
-- as every set was before 0061.
SET LOCAL lock_timeout = '5s';

DROP TABLE passage_prebuild_skips;

ALTER TABLE passage_sets
  DROP CONSTRAINT passage_sets_kept_shape_ck,
  DROP CONSTRAINT passage_sets_kept_for_ck,
  DROP COLUMN kept_since,
  DROP COLUMN kept_for;

DELETE FROM app_schema_migrations WHERE version = 61 AND name = 'passage_sets_kept';
