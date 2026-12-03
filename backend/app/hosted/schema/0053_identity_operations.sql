-- ADR 0055: the operator's side of linking by address, and why a session ended.
--
-- sessions.ended_reason: why a session was ended before its time, told only to whoever presents
-- that session's own token (signed_out_everywhere, identity_removed, method_stopped,
-- link_revoked, signed_out_remotely). NULL for every other end (signing out, expiry, a link
-- nobody accepted, "This isn't my account", deletion).
-- identity_notices.reason gains 'operator': a way the operator removed in an incident.
-- identity_sweep: one row, when the hourly sweep of links nobody accepted last ran and what it
-- did, so the runbook can tell it is alive.
-- account_challenges: the code the operator emails to an account's addresses before deleting or
-- restoring it at the reader's request (only a digest of it, and digests of the addresses it went
-- to), for 72 hours.
--
-- Safe on the live tables: one new column with no default, checks NOT VALID, two new tables;
-- lock_timeout makes a deployment stop rather than queue sign-ins.
--
-- Rollback: backend/scripts/rollback_0053_identity_operations.sql (the runbook says when and how).
SET LOCAL lock_timeout = '5s';

ALTER TABLE sessions
  ADD COLUMN ended_reason TEXT,
  ADD CONSTRAINT ck_sessions_ended_reason
    CHECK (ended_reason IS NULL OR ended_reason IN (
      'signed_out_everywhere', 'identity_removed', 'method_stopped', 'link_revoked',
      'signed_out_remotely')) NOT VALID;

ALTER TABLE identity_notices
  DROP CONSTRAINT ck_identity_notices_reason,
  ADD CONSTRAINT ck_identity_notices_reason
    CHECK (reason IS NULL OR reason IN ('removed', 'not_mine', 'not_accepted', 'operator'))
    NOT VALID;

CREATE TABLE identity_sweep (
  singleton    BOOLEAN PRIMARY KEY DEFAULT true CHECK (singleton),
  last_ran_at  TIMESTAMPTZ NOT NULL,
  removed      INTEGER NOT NULL CHECK (removed >= 0),
  pruned       INTEGER NOT NULL CHECK (pruned >= 0)
);

CREATE TABLE account_challenges (
  owner_id     UUID NOT NULL REFERENCES users(id) ON DELETE CASCADE,
  purpose      TEXT NOT NULL CHECK (purpose IN ('delete', 'restore')),
  code_digest  BYTEA NOT NULL CHECK (octet_length(code_digest) = 32),
  sent_to      BYTEA[] NOT NULL CHECK (cardinality(sent_to) BETWEEN 1 AND 10),
  created_at   TIMESTAMPTZ NOT NULL,
  expires_at   TIMESTAMPTZ NOT NULL,
  failures     INTEGER NOT NULL DEFAULT 0 CHECK (failures >= 0),
  PRIMARY KEY (owner_id, purpose)
);

ALTER TABLE account_challenges ENABLE ROW LEVEL SECURITY;
ALTER TABLE account_challenges FORCE ROW LEVEL SECURITY;
CREATE POLICY account_challenges_owner_isolation ON account_challenges
  USING (owner_id = app_current_owner_id())
  WITH CHECK (owner_id = app_current_owner_id());
