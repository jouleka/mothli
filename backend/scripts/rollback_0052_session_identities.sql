-- Undo migration 0052_session_identities.sql (ADR 0052), for going back to code from before it.
--
-- Run as the migration owner (or the database superuser), in one transaction:
--
--   docker compose -f deploy/compose.yaml exec -T db psql -U postgres -d mothli -v ON_ERROR_STOP=1 \
--     --single-transaction -f - < backend/scripts/rollback_0052_session_identities.sql
--
-- then deploy the older code. Going back further runs the 0051 (link decision) script after
-- this one (newest first). The way of signing in recorded on older sessions stays: it is true, and older code
-- reads it as it reads any other.
SET LOCAL lock_timeout = '5s';

ALTER TABLE sessions DROP CONSTRAINT ck_sessions_identity;

DELETE FROM app_schema_migrations WHERE version = 52 AND name = 'session_identities';
