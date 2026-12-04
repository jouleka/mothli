-- ADR 0052: every session records the way of signing in it was made through, so no session can
-- escape probation by having none.
--
-- DEPLOY ONLY ONCE THE RUNNING CODE RECORDS IT. While this runs, the code already serving keeps
-- making sessions; from the moment the check is added any session made without its way of
-- signing in is refused. The web has recorded it since ADR 0050 and the apps since ADR 0047, so
-- this is safe on a server already running code from ADR 0050 on. It is a change of its own for
-- that reason: on a server still running older code, deploy the code first and this later.
--
-- 0. It refuses to run unless the newest session records its way of signing in (proof that
--    the code serving now records it; on a quiet server, a session made an hour ago proves
--    nothing), and if any session made in the last hour records none (older code still serving
--    somewhere). The deployment then stops here, before anything changes: deploy the code first,
--    sign in once with it, and deploy again. A database with no session at all has nothing to
--    prove and goes on.
--
-- 1. Sessions made before sessions recorded their way of signing in take their account's one
--    way, where it has exactly one (every account had one until ways could be added).
-- 2. Any session still without one is deleted (none is expected): a revoked session row is kept
--    for nothing, and a live one is signed out.
-- 3. The check is added NOT VALID (it applies to every new row at once) and then validated.
--    In this one transaction the ADD takes the table's ACCESS EXCLUSIVE lock and keeps it until
--    the transaction ends, so the validation's scan runs under it: every request that reads or
--    writes a session (any signed-in request, any sign-in) waits until the migration is done.
--    The table holds one row per session ever made, revoked ones included (thousands to tens of
--    thousands on a server of production's size), so the scan is expected to take well under a
--    second. It runs in the deployment's migrate step, before the web starts again with the new
--    code; lock_timeout stops it, rather than queue behind a long request.
--
-- Rollback: backend/scripts/rollback_0052_session_identities.sql (the runbook says when and how).
SET LOCAL lock_timeout = '5s';

-- The refusals, in plain SQL (the migrations hold no procedural block): casting their own
-- words to an integer fails, and the failure carries them.
SELECT ('migration 0052 refused: the newest session (' || count(*) || ') records no way of '
        || 'signing in, so the code serving may not record it yet. Deploy the code first, sign '
        || 'in once with it, then deploy this again (runbook 4j).')::integer
FROM (SELECT identity_id FROM sessions ORDER BY created_at DESC, id DESC LIMIT 1) AS newest
WHERE newest.identity_id IS NULL
HAVING count(*) > 0;

SELECT ('migration 0052 refused: ' || count(*) || ' session(s) made in the last hour record '
        || 'no way of signing in, so code from before ADR 0050 is still serving. Deploy the code '
        || 'first, sign in once with it, then deploy this again (runbook 4j).')::integer
FROM sessions
WHERE identity_id IS NULL AND created_at > now() - interval '1 hour'
HAVING count(*) > 0;

UPDATE sessions AS s
SET identity_id = single.id
FROM (
  SELECT owner_id, (array_agg(id))[1] AS id
  FROM external_identities
  GROUP BY owner_id
  HAVING count(*) = 1
) AS single
WHERE s.identity_id IS NULL AND s.owner_id = single.owner_id;

DELETE FROM sessions WHERE identity_id IS NULL;

ALTER TABLE sessions
  ADD CONSTRAINT ck_sessions_identity CHECK (identity_id IS NOT NULL) NOT VALID;
ALTER TABLE sessions VALIDATE CONSTRAINT ck_sessions_identity;
