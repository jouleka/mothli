-- ADR 0054: connecting a new way of signing in to an account by a matching, proven address.
--
-- sessions.entry_pending: a session made by such a link, limited to reading itself, "Yes, that's
-- mine", "This isn't my account" and signing out until the person answers ("Welcome back").
-- pending_identities gains the kind 'confirm': a weak address waiting for a fresh emailed code.
-- identity_notices gains why a way was removed (reason) and the masked address it was used with
-- (email_hint), so "Someone signed in with Apple using j•••@gmail.com and didn't continue" can be
-- said; never the address itself.
-- address_link_events: one row per automatic link, keyed by an HMAC of the normalised address (a
-- server secret: an address is guessable), for the cap of links per address per day.
-- A partial index on external_identities.email_normalized for the match.
--
-- Safe on the live tables: new columns have no default or a constant one, checks are NOT VALID,
-- the index is on a small table; lock_timeout makes a deployment stop rather than queue sign-ins.
--
-- Rollback: backend/scripts/rollback_0051_link_decision.sql (the runbook says when and how).
SET LOCAL lock_timeout = '5s';

ALTER TABLE sessions ADD COLUMN entry_pending BOOLEAN NOT NULL DEFAULT false;

ALTER TABLE pending_identities
  DROP CONSTRAINT pending_identities_kind_check,
  ADD CONSTRAINT pending_identities_kind_check
    CHECK (kind IN ('create', 'link', 'confirm')) NOT VALID;

ALTER TABLE identity_notices
  ADD COLUMN reason TEXT,
  ADD COLUMN email_hint TEXT,
  ADD CONSTRAINT ck_identity_notices_reason
    CHECK (reason IS NULL OR reason IN ('removed', 'not_mine', 'not_accepted')) NOT VALID,
  ADD CONSTRAINT ck_identity_notices_email_hint
    CHECK (email_hint IS NULL OR length(email_hint) <= 320) NOT VALID;

CREATE TABLE address_link_events (
  address_key  BYTEA NOT NULL CHECK (octet_length(address_key) = 32),
  linked_at    TIMESTAMPTZ NOT NULL
);
CREATE INDEX ix_address_link_events_key ON address_link_events (address_key, linked_at);

CREATE INDEX ix_external_identities_email_normalized
  ON external_identities (email_normalized) WHERE email_normalized IS NOT NULL;
