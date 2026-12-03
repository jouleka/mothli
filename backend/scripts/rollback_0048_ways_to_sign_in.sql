-- Undo migration 0048_ways_to_sign_in.sql (ADR 0051), for going back to code from before it.
--
-- Run as the migration owner (or the database superuser), with the web and worker containers
-- stopped, in one transaction:
--
--   docker compose -f deploy/compose.yaml exec -T db psql -U postgres -d mothli -v ON_ERROR_STOP=1 \
--     --single-transaction -f - < backend/scripts/rollback_0048_ways_to_sign_in.sql
--
-- then deploy the older code, whose one-shot migrate service grants every role exactly its older
-- list again (the sign-in role loses DELETE on external_identities and its rights on
-- identity_notices) and records the schema marker readiness expects. Going back further runs the
-- 0047 script after this one (newest first).
--
-- Ways of signing in a reader added stay (they are ordinary identities); what is lost is how each
-- joined, the accounts' answers about connecting new ways, and the notices' acknowledgements.
SET LOCAL lock_timeout = '5s';

ALTER TABLE identity_notices
  DROP CONSTRAINT ck_identity_notices_client_kind,
  DROP COLUMN mailed_at,
  DROP COLUMN acknowledged_at,
  DROP COLUMN automatic,
  DROP COLUMN client_kind;

ALTER TABLE external_identities
  DROP CONSTRAINT ck_external_identities_linked_via,
  DROP COLUMN confirmed_at,
  DROP COLUMN linked_via;

ALTER TABLE users
  DROP CONSTRAINT ck_users_auto_link,
  DROP COLUMN auto_link_answered_at,
  DROP COLUMN auto_link;

DELETE FROM app_schema_migrations WHERE version = 48 AND name = 'ways_to_sign_in';
