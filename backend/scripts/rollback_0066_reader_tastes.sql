-- Undo migration 0066_reader_tastes.sql (ADR 0066), for going back to code from before it.
--
-- Run as the migration owner (or the database superuser), with the web and worker containers
-- stopped, in one transaction:
--
--   docker compose -f deploy/compose.yaml exec -T db psql -U postgres -d mothli -v ON_ERROR_STOP=1 \
--     --single-transaction -f - < backend/scripts/rollback_0066_reader_tastes.sql
--
-- then deploy the older code, whose one-shot migrate service records the schema marker readiness
-- expects.
--
-- What is lost: which book each reader chose for their free taste, so turned on again they could
-- choose anew. No book, place, mark or conversation. Turning HOSTED_FREE_TASTE off stops the taste
-- on the current code; older code refuses to start on a database that still has this migration.
SET LOCAL lock_timeout = '5s';

DROP TABLE reader_tastes;

DELETE FROM app_schema_migrations WHERE version = 66 AND name = 'reader_tastes';
