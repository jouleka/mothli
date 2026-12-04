-- Undo migration 0051_link_decision.sql (ADR 0054), for going back to code from before it.
--
-- Run as the migration owner (or the database superuser), with the web and worker containers
-- stopped, in one transaction:
--
--   docker compose -f deploy/compose.yaml exec -T db psql -U postgres -d mothli -v ON_ERROR_STOP=1 \
--     --single-transaction -f - < backend/scripts/rollback_0051_link_decision.sql
--
-- then deploy the older code. Going back further runs the 0050 script after this one (newest
-- first). Links nobody accepted are removed first, with their sessions ended and the notices
-- about them answered: older code would treat such a way as one the reader uses and let it
-- sign in without "Welcome back". Sessions still waiting for "Welcome back" are ended (older
-- code would treat them as ordinary); confirm tickets are dropped.
SET LOCAL lock_timeout = '5s';

UPDATE identity_notices AS n SET acknowledged_at = now()
FROM external_identities AS e
WHERE n.owner_id = e.owner_id AND n.identity_id = e.id AND n.acknowledged_at IS NULL
  AND e.linked_via IN ('auto', 'confirmed_code') AND e.accepted_at IS NULL;
UPDATE sessions AS s SET revoked_at = now()
FROM external_identities AS e
WHERE s.owner_id = e.owner_id AND s.identity_id = e.id AND s.revoked_at IS NULL
  AND e.linked_via IN ('auto', 'confirmed_code') AND e.accepted_at IS NULL;
DELETE FROM external_identities
WHERE linked_via IN ('auto', 'confirmed_code') AND accepted_at IS NULL;

UPDATE sessions SET revoked_at = now() WHERE entry_pending AND revoked_at IS NULL;
DELETE FROM pending_identities WHERE kind = 'confirm';

DROP INDEX ix_external_identities_email_normalized;
DROP TABLE address_link_events;

ALTER TABLE identity_notices
  DROP CONSTRAINT ck_identity_notices_email_hint,
  DROP CONSTRAINT ck_identity_notices_reason,
  DROP COLUMN email_hint,
  DROP COLUMN reason;

ALTER TABLE pending_identities
  DROP CONSTRAINT pending_identities_kind_check,
  ADD CONSTRAINT pending_identities_kind_check CHECK (kind IN ('create', 'link'));

ALTER TABLE sessions DROP COLUMN entry_pending;

DELETE FROM app_schema_migrations WHERE version = 51 AND name = 'link_decision';
