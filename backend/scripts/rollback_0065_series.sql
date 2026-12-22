-- Undo migration 0065_series.sql (ADR 0065), for going back to code from before it.
--
-- Run as the migration owner (or the database superuser), with the web and worker containers
-- stopped, in one transaction:
--
--   docker compose -f deploy/compose.yaml exec -T db psql -U postgres -d mothli -v ON_ERROR_STOP=1 \
--     --single-transaction -f - < backend/scripts/rollback_0065_series.sql
--
-- then deploy the older code, whose one-shot migrate service records the schema marker readiness
-- expects.
--
-- What is lost: the readers' series (which books they keep together, and in what order) and their
-- word on who two books share. No book, place, mark or conversation. The older code
-- refuses to start on a database that still has this migration, or a later one.
SET LOCAL lock_timeout = '5s';

DROP TABLE series_links;
DROP TABLE series_books;
DROP TABLE series;
ALTER TABLE books DROP COLUMN series_hint;

DELETE FROM app_schema_migrations WHERE version = 65 AND name = 'series';
