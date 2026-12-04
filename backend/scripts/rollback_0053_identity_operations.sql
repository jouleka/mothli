-- Undo migration 0053_identity_operations.sql (ADR 0055), for going back to code from before it.
--
-- Run as the migration owner (or the database superuser), with the web and worker containers
-- stopped, in one transaction:
--
--   docker compose -f deploy/compose.yaml exec -T db psql -U postgres -d mothli -v ON_ERROR_STOP=1 \
--     --single-transaction -f - < backend/scripts/rollback_0053_identity_operations.sql
--
-- then deploy the older code. Going back further runs the 0052 script after this one (newest
-- first). Notices of a way the operator removed keep their words as an ordinary removal; any
-- challenge waiting for a reply is dropped (the operator sends a new one).
SET LOCAL lock_timeout = '5s';

DROP TABLE account_challenges;
DROP TABLE identity_sweep;

UPDATE identity_notices SET reason = 'removed' WHERE reason = 'operator';
ALTER TABLE identity_notices
  DROP CONSTRAINT ck_identity_notices_reason,
  ADD CONSTRAINT ck_identity_notices_reason
    CHECK (reason IS NULL OR reason IN ('removed', 'not_mine', 'not_accepted')) NOT VALID;

ALTER TABLE sessions
  DROP CONSTRAINT ck_sessions_ended_reason,
  DROP COLUMN ended_reason;

DELETE FROM app_schema_migrations WHERE version = 53 AND name = 'identity_operations';
