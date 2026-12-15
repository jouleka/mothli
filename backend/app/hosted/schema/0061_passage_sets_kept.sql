-- ADR 0062: the passage index of the free catalogue's most-read books, built ahead by the
-- operator's command (app/hosted/companion/passage_prebuild.py) and kept for good.
--
-- Safe on the live tables: two nullable columns (nothing is rewritten) and a new empty table;
-- lock_timeout makes the deployment stop, rather than queue behind a long transaction on
-- passage_sets and hold up every reader's index lookups behind it.
SET LOCAL lock_timeout = '5s';

-- kept_for names the catalogue book a set was built for, as a shelved copy of it names it
-- (books.source_kind, 'gutenberg:<number>'), and kept_since when it was first kept. A kept set is
-- never marked or erased by the daily purge (app/hosted/purge.py); every other set is treated
-- exactly as before. When a later run of the command finds that book's file changed, it builds
-- and keeps the new file's set, and the old set loses both values, so the ordinary 30 days apply
-- to it once no reader holds its file. Nothing else changes: a kept set is reached by a reader
-- only through passage_door and passage_shelf (migration 0060), for their own book of the same
-- file and only for what they have read, as every set is.
--
-- The worker role writes both columns with the UPDATE it already holds on the table (the command
-- runs as that role); the purge role reads them and may update neither.
ALTER TABLE passage_sets
  ADD COLUMN kept_for TEXT,
  ADD COLUMN kept_since TIMESTAMPTZ,
  ADD CONSTRAINT passage_sets_kept_for_ck CHECK (kept_for ~ '^gutenberg:[1-9][0-9]{0,6}$'),
  ADD CONSTRAINT passage_sets_kept_shape_ck CHECK ((kept_for IS NULL) = (kept_since IS NULL));

-- The catalogue books the command could not build, and why, so a later run does not download
-- them again for a while (the command decides how long, by reason) or until --recheck: one row
-- per catalogue book, a reason from a fixed list, and when. No book text, no reader, no owner:
-- a service table like identity_sweep. Only the worker role holds anything on it; row-level
-- security, forced with no policy, keeps every role that does not bypass it out.
CREATE TABLE passage_prebuild_skips (
  kept_for    TEXT PRIMARY KEY CHECK (kept_for ~ '^gutenberg:[1-9][0-9]{0,6}$'),
  reason      TEXT NOT NULL CHECK (reason IN ('too_large', 'unavailable', 'drm', 'no_body',
                                              'unreadable', 'gated', 'no_content', 'busy',
                                              'failed_window', 'other_number', 'internal')),
  checked_at  TIMESTAMPTZ NOT NULL DEFAULT now()
);
ALTER TABLE passage_prebuild_skips ENABLE ROW LEVEL SECURITY;
ALTER TABLE passage_prebuild_skips FORCE ROW LEVEL SECURITY;
