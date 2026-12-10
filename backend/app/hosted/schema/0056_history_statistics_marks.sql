-- ADR 0059 addendum (2026-12-10), performance review R2-N1: the import's refresh of the planner's
-- numbers covers history_marks as well as history_entries.
--
-- A page of a title's marks finds its cursor's mark through the unique (owner_id, entry_id,
-- fingerprint) index. Right after a reader's first large import, before autovacuum has analyzed
-- history_marks, the planner instead read the title's marks with the fingerprint as a filter:
-- linear in the title's size. The import now calls the refresh again once its marks are stored,
-- and the refresh analyzes history_marks when its numbers hold fewer rows than the calling reader
-- alone has, as it already did for history_entries. The same owner, security definer, pinned
-- search path, short lock wait and grants as in 0055 (CREATE OR REPLACE keeps the grants).
-- A lock not had in 2 s leaves both tables' numbers as they were.
-- Rollback: backend/scripts/rollback_0056_history_statistics_marks.sql (the runbook says when and how).
CREATE OR REPLACE FUNCTION history_statistics_refresh()
RETURNS BOOLEAN
LANGUAGE plpgsql
SECURITY DEFINER
SET search_path = pg_catalog, public, pg_temp
SET lock_timeout = '2s'
AS $$ DECLARE ran BOOLEAN := false; BEGIN
  IF (SELECT reltuples FROM pg_catalog.pg_class WHERE oid = 'public.history_entries'::regclass)
     < (SELECT count(*) FROM public.history_entries
        WHERE owner_id = public.app_current_owner_id()) THEN
    ANALYZE public.history_entries;
    ran := true;
  END IF;
  IF (SELECT reltuples FROM pg_catalog.pg_class WHERE oid = 'public.history_marks'::regclass)
     < (SELECT count(*) FROM public.history_marks
        WHERE owner_id = public.app_current_owner_id()) THEN
    ANALYZE public.history_marks;
    ran := true;
  END IF;
  RETURN ran;
EXCEPTION WHEN lock_not_available THEN
  RETURN false;
END;
$$;

REVOKE ALL ON FUNCTION history_statistics_refresh() FROM PUBLIC;
