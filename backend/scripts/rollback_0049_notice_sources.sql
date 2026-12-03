-- Undo migration 0049_notice_sources.sql (ADR 0051), for going back to code from before it.
--
-- Run as the migration owner (or the database superuser), with the web and worker containers
-- stopped, in one transaction:
--
--   docker compose -f deploy/compose.yaml exec -T db psql -U postgres -d mothli -v ON_ERROR_STOP=1 \
--     --single-transaction -f - < backend/scripts/rollback_0049_notice_sources.sql
--
-- then deploy the older code. Going back further runs the 0048 script after this one (newest
-- first). What is lost: which session made each change and which way each notice was about.
SET LOCAL lock_timeout = '5s';

ALTER TABLE identity_notices
  DROP COLUMN identity_id,
  DROP COLUMN made_by_session;

DELETE FROM app_schema_migrations WHERE version = 49 AND name = 'notice_sources';
