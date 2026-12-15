-- ADR 0062: the passage index of the free catalogue's most-read books, built ahead by the
-- operator's command (app/hosted/companion/passage_prebuild.py) and kept for good.
--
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
