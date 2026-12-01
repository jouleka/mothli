-- ADR 0047: a reader's answer to "may Mothli send your reading and your questions to its AI
-- companies?", per account, with the version of the text and processor list they answered
-- (AI_CONSENT_VERSION). Asked by the apps after the first sign-in on a device; the web asks once
-- its own screen ships (AI_CONSENT_REQUIRED_ON_WEB).
--
-- Append-only: every answer is a new row and the latest (the highest seq) is the one that holds;
-- never the latest by time, which a clock stepped back would reorder. The history is
-- the reader's, in their copy of their data, and goes with their account (the purge erases every
-- table with an owner_id). The tenant role may read and add rows, never change or remove one; the
-- worker reads the latest before it starts a reader's background work.
--
-- A new table: nothing existing is rewritten, and no row is written for any reader, so every
-- account starts with no answer at all. What "no answer" allows is the server's rule
-- (app/hosted/consent.py), not a row's.
CREATE TABLE ai_consents (
  owner_id         UUID NOT NULL REFERENCES users(id) ON DELETE CASCADE,
  id               UUID NOT NULL DEFAULT gen_random_uuid(),
  -- The order answers were written in, from a sequence (each reader's answers are written one at
  -- a time, under a lock), so it is the order the reader gave them whatever the clock says.
  seq              BIGINT GENERATED ALWAYS AS IDENTITY UNIQUE,
  consent_version  INTEGER NOT NULL CHECK (consent_version BETWEEN 1 AND 1000000),
  decision         TEXT NOT NULL CHECK (decision IN ('granted', 'declined', 'withdrawn')),
  decided_at       TIMESTAMPTZ NOT NULL DEFAULT clock_timestamp(),
  -- Where the answer was given: the browser or one of the apps (sessions.client_kind).
  client_kind      TEXT NOT NULL CHECK (client_kind IN ('web', 'ios', 'android')),
  PRIMARY KEY (owner_id, id)
);

CREATE INDEX ix_ai_consents_owner_latest ON ai_consents (owner_id, seq DESC);

ALTER TABLE ai_consents ENABLE ROW LEVEL SECURITY;
ALTER TABLE ai_consents FORCE ROW LEVEL SECURITY;
CREATE POLICY ai_consents_owner_isolation ON ai_consents
  USING (owner_id = app_current_owner_id())
  WITH CHECK (owner_id = app_current_owner_id());
