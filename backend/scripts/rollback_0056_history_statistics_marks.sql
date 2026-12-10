-- Undo migration 0056_history_statistics_marks.sql (ADR 0059 addendum), for going back to code
-- from before it.
--
-- Run as the migration owner (or the database superuser), with the web and worker containers
-- stopped, in one transaction:
--
--   docker compose -f deploy/compose.yaml exec -T db psql -U postgres -d mothli -v ON_ERROR_STOP=1 \
--     --single-transaction -f - < backend/scripts/rollback_0056_history_statistics_marks.sql
--
-- then deploy the older code, whose one-shot migrate service records the schema marker readiness
-- expects. Going back further runs the 0055 script after this one (newest first).
--
-- What is lost: nothing a reader made. The import's refresh analyzes history_entries alone again,
-- as 0055 wrote it; CREATE OR REPLACE keeps the function's grants.
SET LOCAL lock_timeout = '5s';

CREATE OR REPLACE FUNCTION history_statistics_refresh()
RETURNS BOOLEAN
LANGUAGE plpgsql
SECURITY DEFINER
SET search_path = pg_catalog, public, pg_temp
SET lock_timeout = '2s'
AS $$ BEGIN
  IF (SELECT reltuples FROM pg_catalog.pg_class WHERE oid = 'public.history_entries'::regclass)
     >= (SELECT count(*) FROM public.history_entries
         WHERE owner_id = public.app_current_owner_id()) THEN
    RETURN false;
  END IF;
  ANALYZE public.history_entries;
  RETURN true;
EXCEPTION WHEN lock_not_available THEN
  RETURN false;
END;
$$;

DELETE FROM app_schema_migrations WHERE version = 56 AND name = 'history_statistics_marks';
