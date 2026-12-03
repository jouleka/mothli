-- Undo migration 0047_identity_addresses.sql (ADR 0050), for going back to code from before it.
--
-- Run as the migration owner (or the database superuser), with the web and worker containers
-- stopped, in one transaction:
--
--   docker compose -f deploy/compose.yaml exec -T db psql -U postgres -d mothli -v ON_ERROR_STOP=1 \
--     --single-transaction -f - < backend/scripts/rollback_0047_identity_addresses.sql
--
-- then deploy the older code, whose one-shot migrate service grants every role exactly its older
-- list again and records the schema marker readiness expects. Going back further runs the 0046
-- and then the 0045 script after this one (newest first).
--
-- Only what each identity's address was worth is lost; it is recorded again at the next sign-in
-- once the newer code is back. No session, account or identity changes.
SET LOCAL lock_timeout = '5s';

ALTER TABLE external_identities
  DROP CONSTRAINT ck_external_identities_email_strength,
  DROP COLUMN email_checked_at,
  DROP COLUMN email_strength,
  DROP COLUMN email_normalized;

DELETE FROM app_schema_migrations WHERE version = 47 AND name = 'identity_addresses';
