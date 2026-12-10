-- Undo migration 0055_reading_history.sql (ADR 0059), for going back to code from before it.
--
-- Run as the migration owner (or the database superuser), with the web and worker containers
-- stopped, in one transaction:
--
--   docker compose -f deploy/compose.yaml exec -T db psql -U postgres -d mothli -v ON_ERROR_STOP=1 \
--     --single-transaction -f - < backend/scripts/rollback_0055_reading_history.sql
--
-- then deploy the older code, whose one-shot migrate service grants every role exactly its older
-- list again and records the schema marker readiness expects. Going back further runs the 0054
-- script after this one (newest first).
--
-- What is lost: every reader's history brought in from other reading apps, their books, ratings,
-- reviews, highlights and notes. Turning HOSTED_HISTORY_IMPORT off hides them and keeps them;
-- run this only with the owner's yes, and always run deploy/backup.sh first and see its last line
-- say "backup ok": that backup is encrypted and kept off the server. Make no other dump of these
-- tables; a plain pg_dump writes every reader's highlights unencrypted wherever it runs.
SET LOCAL lock_timeout = '5s';

DROP FUNCTION history_statistics_refresh();
DROP TABLE history_marks;
DROP TABLE history_entries;

DELETE FROM app_schema_migrations WHERE version = 55 AND name = 'reading_history';
