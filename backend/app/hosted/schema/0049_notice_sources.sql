-- ADR 0051 (amended): where each notice of a change to how an account signs in came from, so the
-- session that made a change can never be the one that clears its notice from every device.
--
-- identity_notices.made_by_session: the session that made the change (its sessions.id).
-- identity_notices.identity_id: the way of signing in the notice is about, when it is about one;
-- a session made through that way cannot clear it either. Both NULL on every notice written
-- before, which any session may acknowledge as before.
--
-- Safe on the live table: nullable columns, so nothing is rewritten; lock_timeout makes a
-- deployment stop rather than queue sign-ins behind it.
--
-- Rollback: backend/scripts/rollback_0049_notice_sources.sql (the runbook says when and how).
SET LOCAL lock_timeout = '5s';

ALTER TABLE identity_notices
  ADD COLUMN made_by_session UUID,
  ADD COLUMN identity_id UUID;
