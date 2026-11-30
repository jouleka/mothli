-- Undo migration 0045_native_sessions.sql (ADR 0047), for going back to code from before it.
--
-- Run as the migration owner (or the database superuser), with the web and worker containers
-- stopped, in one transaction:
--
--   docker compose -f deploy/compose.yaml exec -T db psql -U postgres -d mothli -v ON_ERROR_STOP=1 \
--     --single-transaction -f - < backend/scripts/rollback_0045_native_sessions.sql
--
-- then deploy the older code: its one-shot migrate service (scripts/hosted_roles.py deploy)
-- grants every role exactly its older list again and records the schema marker readiness
-- expects. Run it before that deployment, never after the newer code starts again.
--
-- Every native session is revoked first: the older code has no client_kind filter, so a native
-- token sent as the browser cookie would otherwise still sign in (read-only, as its CSRF token
-- was never handed out). Readers on the apps sign in again once the newer code is back.
-- Dropping the columns is a catalogue change, like adding them; no row is rewritten.
SET LOCAL lock_timeout = '5s';

UPDATE sessions SET revoked_at = now()
WHERE client_kind <> 'web' AND revoked_at IS NULL;

DROP TABLE identity_notices;
DROP TABLE pending_identities;
DROP TABLE native_attempt_nonces;

ALTER TABLE oidc_login_attempts
  DROP CONSTRAINT ck_oidc_login_attempts_intent,
  DROP COLUMN session_id,
  DROP COLUMN intent;

ALTER TABLE sessions
  DROP CONSTRAINT ck_sessions_client_kind,
  DROP COLUMN authenticated_at,
  DROP COLUMN identity_id,
  DROP COLUMN device_id,
  DROP COLUMN client_kind;

DELETE FROM app_schema_migrations WHERE version = 45 AND name = 'native_sessions';
