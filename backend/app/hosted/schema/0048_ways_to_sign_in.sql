-- ADR 0051: ways to sign in, managed by the reader (list, add with a fresh sign-in and a
-- confirmation, remove), the account's setting for connecting new ways automatically, and notices
-- of each change kept until the reader acknowledges them.
--
-- users.auto_link: whether a new way of signing in may later join this account by a matching,
-- proven address ('on'), may not ('off'), or the reader has not been asked ('unasked'; how that
-- behaves is AUTO_LINK_EXISTING). Every existing account starts 'unasked'. auto_link_answered_at:
-- when the reader answered the one-time question or acknowledged the one-time notice.
--
-- external_identities.linked_via: how the identity joined its account ('created' with it,
-- 'added' by the reader, and two ways later steps add); confirmed_at: when a newly joined way was
-- confirmed from an older one (a later step). Every existing identity was created with its account.
--
-- identity_notices gains the kind of client the change was made from ('web', 'ios', 'android';
-- the notice names the device), whether it was an automatic change, when it was acknowledged,
-- and when it was emailed (a later step).
--
-- Safe on the live tables: every new column has no default or a constant one and every CHECK is
-- NOT VALID (existing rows hold the constant defaults, which satisfy them), so no table is
-- rewritten or scanned under its lock; lock_timeout makes a deployment stop rather than queue
-- sign-ins behind it.
--
-- Rollback: backend/scripts/rollback_0048_ways_to_sign_in.sql (the runbook says when and how).
SET LOCAL lock_timeout = '5s';

ALTER TABLE users
  ADD COLUMN auto_link TEXT NOT NULL DEFAULT 'unasked',
  ADD COLUMN auto_link_answered_at TIMESTAMPTZ,
  ADD CONSTRAINT ck_users_auto_link CHECK (auto_link IN ('on', 'off', 'unasked')) NOT VALID;

ALTER TABLE external_identities
  ADD COLUMN linked_via TEXT NOT NULL DEFAULT 'created',
  ADD COLUMN confirmed_at TIMESTAMPTZ,
  ADD CONSTRAINT ck_external_identities_linked_via
    CHECK (linked_via IN ('created', 'added', 'auto', 'confirmed_code')) NOT VALID;

ALTER TABLE identity_notices
  ADD COLUMN client_kind TEXT,
  ADD COLUMN automatic BOOLEAN NOT NULL DEFAULT false,
  ADD COLUMN acknowledged_at TIMESTAMPTZ,
  ADD COLUMN mailed_at TIMESTAMPTZ,
  ADD CONSTRAINT ck_identity_notices_client_kind
    CHECK (client_kind IS NULL OR client_kind IN ('web', 'ios', 'android')) NOT VALID;
