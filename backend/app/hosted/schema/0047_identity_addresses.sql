-- ADR 0050: what each sign-in identity's email address is worth, recorded at every sign-in.
--
-- email_normalized is the address in its one canonical form (app/hosted/auth/addresses.py
-- normalize_email), or NULL when there is no address or it has no canonical form. email_strength
-- is 'strong' (the person signing in can read that mailbox now, as far as Mothli can tell),
-- 'weak' (verified once, may have changed hands) or 'none' (missing, unverified, Apple's private
-- relay, or no canonical form).
-- email_checked_at is when both were last recorded; NULL means never, and such a row takes part in
-- nothing that reads them. Nothing links accounts on them yet; a later step will, after a backfill
-- by the same function (it lives in Python, so it is not done here).
--
-- Safe on the live table: the new columns have no default or a constant one, and the CHECK is
-- NOT VALID (every existing row has the constant 'none', which satisfies it), so the table is not
-- rewritten or scanned under the lock; lock_timeout makes a deployment stop rather than hold
-- sign-ins behind it. The index the matching will read (across accounts, by address) comes with
-- the step that matches.
--
-- Rollback: backend/scripts/rollback_0047_identity_addresses.sql (the runbook says when and how).
SET LOCAL lock_timeout = '5s';

ALTER TABLE external_identities
  ADD COLUMN email_normalized TEXT,
  ADD COLUMN email_strength TEXT NOT NULL DEFAULT 'none',
  ADD COLUMN email_checked_at TIMESTAMPTZ,
  ADD CONSTRAINT ck_external_identities_email_strength
    CHECK (email_strength IN ('strong', 'weak', 'none')) NOT VALID;
