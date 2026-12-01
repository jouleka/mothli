-- ADR 0047: native clients (the iOS and Android apps) sign in with a bearer session kept in the
-- same sessions table as the browser's cookie session.
--
-- Safe on the live sessions table: every ADD COLUMN below has no default or a constant one, so
-- PostgreSQL (11 and later) records it in the catalogue and rewrites no row. The one CHECK is
-- added NOT VALID: it holds for every row written from now on, and every row already there has
-- the constant default 'web', which satisfies it; no scan runs under the lock. The lock this
-- takes is brief, but it queues behind any open transaction on the table, and every sign-in
-- queues behind it: lock_timeout makes the migration give up (and the deployment stop, to be
-- run again) instead of holding sign-ins for longer than a few seconds.
--
-- Rollback: backend/scripts/rollback_0045_native_sessions.sql (the runbook says when and how).
SET LOCAL lock_timeout = '5s';

ALTER TABLE sessions
  -- Which client the session was issued to. Kinds never cross: a web token is refused as a
  -- bearer token and a native token as a cookie (app/hosted/auth/repository.py).
  ADD COLUMN client_kind TEXT NOT NULL DEFAULT 'web',
  -- A random id per app install, chosen by the app; not a security binding (ADR 0047).
  ADD COLUMN device_id UUID,
  -- The external_identities.id that signed this session in (NULL for sessions made before).
  ADD COLUMN identity_id UUID,
  -- auth_time (or iat) of the ID token behind the session; NULL is "not recent".
  ADD COLUMN authenticated_at TIMESTAMPTZ,
  ADD CONSTRAINT ck_sessions_client_kind
    CHECK (client_kind IN ('web', 'ios', 'android')) NOT VALID;

-- The web's step-up and "add a sign-in method" attempts (used from ADR 0047's identity step);
-- every attempt written so far, and every one the web writes until then, is a plain sign-in.
ALTER TABLE oidc_login_attempts
  ADD COLUMN intent TEXT NOT NULL DEFAULT 'sign_in',
  ADD COLUMN session_id UUID,
  ADD CONSTRAINT ck_oidc_login_attempts_intent
    CHECK (intent IN ('sign_in', 'reauth', 'add_identity')) NOT VALID;

-- Native sign-in attempts are stateless and signed (POST /api/auth/native/start writes
-- nothing); each attempt's nonce is recorded here once, only after an ID token carrying it has
-- been verified, so a second use is refused. A service table: no owner, no tenant content, read
-- and written only by the sign-in role. Expired rows are removed on every insert.
CREATE TABLE native_attempt_nonces (
  nonce_digest BYTEA PRIMARY KEY CHECK (octet_length(nonce_digest) = 32),
  expires_at   TIMESTAMPTZ NOT NULL
);

CREATE INDEX ix_native_attempt_nonces_expiry ON native_attempt_nonces (expires_at);

-- A verified identity Mothli does not know yet, waiting 15 minutes for the person to choose
-- "create a new account" ('create'), or for the account holder's own fresh session to confirm
-- adding it ('link', ADR 0047's identity step). Single use, keyed by the digest of a random
-- ticket; a native 'create' is bound to the platform and app install that signed in, and only
-- they may use it. A service table: the owner it may be linked to is deliberately not named
-- owner_id, so no owner policy, export or purge treats it as anyone's data; rows live 15 minutes.
CREATE TABLE pending_identities (
  digest          BYTEA PRIMARY KEY CHECK (octet_length(digest) = 32),
  kind            TEXT NOT NULL CHECK (kind IN ('create', 'link')),
  issuer          TEXT NOT NULL,
  subject         TEXT NOT NULL CHECK (length(subject) BETWEEN 1 AND 255),
  email           TEXT,
  email_verified  BOOLEAN NOT NULL,
  display_name    TEXT NOT NULL,
  platform        TEXT CHECK (platform IS NULL OR platform IN ('ios', 'android')),
  device_id       UUID,
  target_owner    UUID,
  target_session  UUID,
  created_at      TIMESTAMPTZ NOT NULL,
  expires_at      TIMESTAMPTZ NOT NULL,
  CHECK (expires_at > created_at),
  CHECK ((platform IS NULL) = (device_id IS NULL)),
  CHECK ((kind = 'create') = (target_owner IS NULL AND target_session IS NULL))
);

CREATE INDEX ix_pending_identities_expiry ON pending_identities (expires_at);

-- What changed about how an account signs in, shown on every signed-in device (ADR 0047's
-- identity step). An owner table, isolated like sessions. No runtime role is granted anything on
-- it until that step's code exists.
CREATE TABLE identity_notices (
  owner_id    UUID NOT NULL REFERENCES users(id) ON DELETE CASCADE,
  id          UUID NOT NULL DEFAULT gen_random_uuid(),
  kind        TEXT NOT NULL
              CHECK (kind IN ('identity_added', 'identity_removed', 'signed_out_everywhere')),
  provider    TEXT CHECK (provider IS NULL OR length(provider) BETWEEN 1 AND 64),
  created_at  TIMESTAMPTZ NOT NULL,
  PRIMARY KEY (owner_id, id)
);

CREATE INDEX ix_identity_notices_owner_time ON identity_notices (owner_id, created_at);

ALTER TABLE identity_notices ENABLE ROW LEVEL SECURITY;
ALTER TABLE identity_notices FORCE ROW LEVEL SECURITY;
CREATE POLICY identity_notices_owner_isolation ON identity_notices
  USING (owner_id = app_current_owner_id())
  WITH CHECK (owner_id = app_current_owner_id());
