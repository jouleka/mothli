-- Undo migration 0046_ai_consent.sql (ADR 0047), for going back to code from before it.
--
-- Run as the migration owner (or the database superuser), with the web and worker containers
-- stopped, in one transaction:
--
--   docker compose -f deploy/compose.yaml exec -T db psql -U postgres -d mothli -v ON_ERROR_STOP=1 \
--     --single-transaction -f - < backend/scripts/rollback_0046_ai_consent.sql
--
-- then deploy the older code, whose one-shot migrate service grants every role exactly its older
-- list again and records the schema marker readiness expects. Going back further than 0045 runs
-- rollback_0045_native_sessions.sql after this one (newest first).
--
-- Every reader's answers about AI consent are lost: the table goes with them. The apps ask again
-- once the newer code is back; take a copy first (pg_dump -t ai_consents) if they must be kept.
SET LOCAL lock_timeout = '5s';

DROP TABLE ai_consents;

DELETE FROM app_schema_migrations WHERE version = 46 AND name = 'ai_consent';
