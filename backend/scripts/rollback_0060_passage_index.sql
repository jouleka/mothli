-- Undo migration 0060_passage_index.sql (ADR 0060 step 3), for going back to code from before it.
--
-- Run as the migration owner (or the database superuser), with the web and worker containers
-- stopped, in one transaction:
--
--   docker compose -f deploy/compose.yaml exec -T db psql -U postgres -d mothli -v ON_ERROR_STOP=1 \
--     --single-transaction -f - < backend/scripts/rollback_0060_passage_index.sql
--
-- then deploy the older code, whose one-shot migrate service records the schema marker readiness
-- expects. Going back further runs the older scripts after this one (newest first); 0057 to 0059
-- have none.
--
-- What is lost: nothing a reader made. The passage index (numbers worked out from book files,
-- rebuilt by the worker if the newer code comes back) with the purge's marks on the sets nobody
-- holds, and the passage_index jobs, with their attempts. Those jobs never spend, so no cost row
-- names one; if one does, the delete fails and nothing is changed. The audit trail keeps their content-free lines.
SET LOCAL lock_timeout = '5s';

DROP FUNCTION passage_door(UUID[], TEXT, TEXT, HALFVEC, INTEGER);
DROP FUNCTION passage_shelf(UUID[], TEXT, TEXT);
DROP TABLE passages;
DROP TABLE passage_chapters;
DROP TABLE passage_sets;

DELETE FROM jobs WHERE kind = 'passage_index';

DROP INDEX ux_jobs_one_pending_companion_job;
CREATE UNIQUE INDEX ux_jobs_one_pending_companion_job
  ON jobs (owner_id, kind, COALESCE(book_id, '00000000-0000-0000-0000-000000000000'::uuid))
  WHERE state = 'pending' AND kind IN ('chapter_notes', 'recollect', 'story_memory');

ALTER TABLE jobs DROP CONSTRAINT jobs_kind_ck;
ALTER TABLE jobs DROP CONSTRAINT jobs_companion_shape_ck;
ALTER TABLE jobs
  ADD CONSTRAINT jobs_kind_ck
    CHECK (kind IN ('chapter_notes', 'recollect', 'story_memory')),
  ADD CONSTRAINT jobs_companion_shape_ck
    CHECK (kind NOT IN ('chapter_notes', 'story_memory') OR book_id IS NOT NULL);

DELETE FROM app_schema_migrations WHERE version = 60 AND name = 'passage_index';
