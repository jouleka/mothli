-- ADR 0052: probation for a way of signing in that joined an account without the reader's own
-- word counts from the moment the reader accepted it ("Yes, that's mine" when signing in through
-- it, set by the later step that links by address), never from when it was linked.
--
-- external_identities.accepted_at: that moment; NULL on every identity there is (none of them
-- joined that way) and on a link not yet accepted.
--
-- Safe on the live table: a nullable column, so nothing is rewritten; lock_timeout makes a
-- deployment stop rather than queue sign-ins behind it.
--
-- Rollback: backend/scripts/rollback_0050_probation.sql (the runbook says when and how).
SET LOCAL lock_timeout = '5s';

ALTER TABLE external_identities ADD COLUMN accepted_at TIMESTAMPTZ;
