-- Undo migration 0050_probation.sql (ADR 0052), for going back to code from before it.
--
-- Run as the migration owner (or the database superuser), with the web and worker containers
-- stopped, in one transaction:
--
--   docker compose -f deploy/compose.yaml exec -T db psql -U postgres -d mothli -v ON_ERROR_STOP=1 \
--     --single-transaction -f - < backend/scripts/rollback_0050_probation.sql
--
-- then deploy the older code. Going back further runs the 0049 script after this one (newest
-- first). What is lost: when each automatically linked way was accepted.
SET LOCAL lock_timeout = '5s';

ALTER TABLE external_identities DROP COLUMN accepted_at;

DELETE FROM app_schema_migrations WHERE version = 50 AND name = 'probation';
