-- ADR 0060 step 3: the passage index. For each book file, the positions of its 1,500-character
-- windows and the meaning of each as numbers, worked out once and shared by every reader with that
-- file, held by the notes account like story memory's editions (0032). No text and no words of the
-- book are kept. A reader reaches it only through two functions below, which find the reader from
-- the transaction's owner setting and hand out positions of windows the reader has read in full,
-- and nothing else.

-- One index per file, split, window version and model. A set is served as its chapters are
-- finished: ready_at only says every content chapter is in. A set marked failed serves nothing.
-- building_token and building_until are a run's hold on the set while it builds; they name no
-- reader or job. no_holder_since is the daily purge's mark, as an edition's is (0034): when it
-- first found no reader holding the file. It clears the mark when a holder is back and erases
-- the set once the mark is 30 days old. A time and nothing else; the purge may update this
-- column of the table and no other (app/hosted/tenant/grants.py).
CREATE TABLE passage_sets (
  owner_id        UUID NOT NULL REFERENCES notes_account (account_id),
  id              UUID NOT NULL DEFAULT gen_random_uuid(),
  file_hash       TEXT NOT NULL CHECK (file_hash ~ '^[0-9a-f]{64}$'),
  split_hash      TEXT NOT NULL CHECK (split_hash ~ '^[0-9a-f]{64}$'),
  windows         TEXT NOT NULL CHECK (windows ~ '^[a-z0-9.-]{1,40}$'),
  model           TEXT NOT NULL CHECK (model ~ '^[a-z0-9.-]{1,60}:[0-9a-f]{16}$'),
  dimensions      INTEGER NOT NULL CHECK (dimensions BETWEEN 1 AND 4000),
  building_token  UUID,
  building_until  TIMESTAMPTZ,
  ready_at        TIMESTAMPTZ,
  failed_at       TIMESTAMPTZ,
  no_holder_since TIMESTAMPTZ,
  created_at      TIMESTAMPTZ NOT NULL DEFAULT now(),
  PRIMARY KEY (owner_id, id),
  CONSTRAINT passage_sets_one_per_file UNIQUE (owner_id, file_hash, split_hash, windows, model),
  CONSTRAINT passage_sets_hold_shape_ck
    CHECK ((building_token IS NULL) = (building_until IS NULL))
);

-- A finished chapter: its row is written in the same transaction as the last of its windows,
-- so a chapter is either whole or absent to every reader (the door and the shelf serve only
-- chapters with this row). length is the chapter's characters, spaces collapsed.
CREATE TABLE passage_chapters (
  owner_id  UUID NOT NULL,
  set_id    UUID NOT NULL,
  atom      INTEGER NOT NULL CHECK (atom > 0),
  length    INTEGER NOT NULL CHECK (length >= 0),
  PRIMARY KEY (owner_id, set_id, atom),
  FOREIGN KEY (owner_id, set_id) REFERENCES passage_sets (owner_id, id) ON DELETE CASCADE
);

-- One window: where it starts and ends in the chapter (the read map's count) and its meaning.
-- The number of values is the set's dimensions. No vector index: search is exact, over the
-- windows the door has already kept (ADR 0060 section 6). A long chapter's windows are stored in
-- batches, so a run can stop and the next go on; they hang from the set, not the chapter, and
-- are served only once the chapter's row is in.
CREATE TABLE passages (
  owner_id      UUID NOT NULL,
  set_id        UUID NOT NULL,
  atom          INTEGER NOT NULL,
  start_offset  INTEGER NOT NULL CHECK (start_offset >= 0),
  end_offset    INTEGER NOT NULL CHECK (end_offset > start_offset),
  meaning       HALFVEC NOT NULL,
  PRIMARY KEY (owner_id, set_id, atom, start_offset),
  FOREIGN KEY (owner_id, set_id) REFERENCES passage_sets (owner_id, id) ON DELETE CASCADE
);

ALTER TABLE passage_sets ENABLE ROW LEVEL SECURITY;
ALTER TABLE passage_sets FORCE ROW LEVEL SECURITY;
CREATE POLICY passage_sets_owner_isolation ON passage_sets
  USING (owner_id = app_current_owner_id())
  WITH CHECK (owner_id = app_current_owner_id());
ALTER TABLE passage_chapters ENABLE ROW LEVEL SECURITY;
ALTER TABLE passage_chapters FORCE ROW LEVEL SECURITY;
CREATE POLICY passage_chapters_owner_isolation ON passage_chapters
  USING (owner_id = app_current_owner_id())
  WITH CHECK (owner_id = app_current_owner_id());
ALTER TABLE passages ENABLE ROW LEVEL SECURITY;
ALTER TABLE passages FORCE ROW LEVEL SECURITY;
CREATE POLICY passages_owner_isolation ON passages
  USING (owner_id = app_current_owner_id())
  WITH CHECK (owner_id = app_current_owner_id());

-- The job that builds a set, one per reader and book like story memory's: it names its book and
-- no credential, and at most one waits for an owner and book.
ALTER TABLE jobs DROP CONSTRAINT jobs_kind_ck;
ALTER TABLE jobs DROP CONSTRAINT jobs_companion_shape_ck;
ALTER TABLE jobs
  ADD CONSTRAINT jobs_kind_ck
    CHECK (kind IN ('chapter_notes', 'recollect', 'story_memory', 'passage_index')),
  ADD CONSTRAINT jobs_companion_shape_ck
    CHECK (kind NOT IN ('chapter_notes', 'story_memory', 'passage_index') OR book_id IS NOT NULL);

DROP INDEX ux_jobs_one_pending_companion_job;
CREATE UNIQUE INDEX ux_jobs_one_pending_companion_job
  ON jobs (owner_id, kind, COALESCE(book_id, '00000000-0000-0000-0000-000000000000'::uuid))
  WHERE state = 'pending' AND kind IN ('chapter_notes', 'recollect', 'story_memory',
                                       'passage_index');

-- The chapters of each of the reader's live books that its set has finished, with their lengths.
-- books NULL means every live book of theirs. Only a set for the reader's own file (both
-- fingerprints), the given window version and model, and not marked failed. No row at all for a
-- caller with no owner setting, the notes account itself, a book that is not the caller's live
-- book, or a book of theirs with no fingerprint. It says nothing about what was read. So a set
-- the purge marked as held by nobody is served to nobody, here or by the door, until a reader
-- holds its file again.
CREATE FUNCTION passage_shelf(books UUID[], windows TEXT, model TEXT)
RETURNS TABLE (book_id UUID, atom INTEGER, length INTEGER)
LANGUAGE sql
STABLE
SECURITY DEFINER
SET search_path = pg_catalog, public, pg_temp
AS $$
  WITH reader AS MATERIALIZED (
    SELECT mine.id, mine.file_hash, mine.split_hash
    FROM public.books AS mine
    WHERE mine.owner_id = public.app_current_owner_id()
      AND (passage_shelf.books IS NULL OR mine.id = ANY (passage_shelf.books))
      AND mine.deleted_at IS NULL
      AND mine.file_hash IS NOT NULL
      AND mine.split_hash IS NOT NULL
      AND NOT EXISTS (SELECT 1 FROM public.notes_account AS notes
                      WHERE notes.account_id = mine.owner_id)
  )
  SELECT reader.id, chapter.atom, chapter.length
  FROM reader
  JOIN public.notes_account AS notes ON true
  JOIN public.passage_sets AS index_set
    ON index_set.owner_id = notes.account_id
   AND index_set.file_hash = reader.file_hash
   AND index_set.split_hash = reader.split_hash
   AND index_set.windows = passage_shelf.windows
   AND index_set.model = passage_shelf.model
   AND index_set.failed_at IS NULL
  JOIN public.passage_chapters AS chapter
    ON (chapter.owner_id, chapter.set_id) = (index_set.owner_id, index_set.id)
  ORDER BY reader.id, chapter.atom
$$;

-- The door: the windows of the reader's books closest in meaning to the question, among the
-- windows the reader has read in full, and no others (ADR 0060 section 1, E1).
--   * The reader is the transaction's owner setting, never an argument, and each book must be
--     their own live book with both fingerprints; the notes account is refused.
--   * The read map is merged as the companion merges it (catalog.py _merged): stretches that
--     touch or are one character apart are one. A stored stretch [a, b) becomes [a, b + 1), the
--     union is taken, and a window [s, e) is read in full when [s, e + 1) lies inside it. The
--     ranges are of bigint, so b + 1 cannot overflow at the largest offset an INTEGER holds.
--     Every source counts (read, told, import); skimmed pages are never read here.
--   * Only finished chapters of a set that is not marked failed, ready or still building.
--   * Windows not read in full are removed before any distance is computed, so they cannot change
--     which windows come back or their order. Exact search; no index is used for the distance.
-- Positions and distances only; never text. At most 60 rows.
CREATE FUNCTION passage_door(books UUID[], windows TEXT, model TEXT, meaning HALFVEC,
                             want INTEGER)
RETURNS TABLE (book_id UUID, atom INTEGER, start_offset INTEGER, end_offset INTEGER,
               distance DOUBLE PRECISION)
LANGUAGE sql
STABLE
SECURITY DEFINER
SET search_path = pg_catalog, public, pg_temp
AS $$
  WITH reader AS MATERIALIZED (
    SELECT mine.owner_id, mine.id, mine.incarnation, mine.file_hash, mine.split_hash
    FROM public.books AS mine
    WHERE mine.owner_id = public.app_current_owner_id()
      AND (passage_door.books IS NULL OR mine.id = ANY (passage_door.books))
      AND mine.deleted_at IS NULL
      AND mine.file_hash IS NOT NULL
      AND mine.split_hash IS NOT NULL
      AND NOT EXISTS (SELECT 1 FROM public.notes_account AS notes
                      WHERE notes.account_id = mine.owner_id)
  ),
  shelf AS MATERIALIZED (
    SELECT reader.owner_id, reader.id AS book_id, reader.incarnation,
           index_set.owner_id AS set_owner, index_set.id AS set_id
    FROM reader
    JOIN public.notes_account AS notes ON true
    JOIN public.passage_sets AS index_set
      ON index_set.owner_id = notes.account_id
     AND index_set.file_hash = reader.file_hash
     AND index_set.split_hash = reader.split_hash
     AND index_set.windows = passage_door.windows
     AND index_set.model = passage_door.model
     AND index_set.failed_at IS NULL
     AND index_set.dimensions = public.vector_dims(passage_door.meaning)
  ),
  read AS MATERIALIZED (
    SELECT shelf.book_id, shelf.set_owner, shelf.set_id, marked.atom,
           range_agg(int8range(marked.start_offset, marked.end_offset::bigint + 1)) AS stretches
    FROM shelf
    JOIN public.read_ranges AS marked
      ON (marked.owner_id, marked.book_id, marked.book_incarnation)
       = (shelf.owner_id, shelf.book_id, shelf.incarnation)
    GROUP BY shelf.book_id, shelf.set_owner, shelf.set_id, marked.atom
  ),
  eligible AS MATERIALIZED (
    SELECT read.book_id, window_row.atom, window_row.start_offset, window_row.end_offset,
           window_row.meaning
    FROM read
    JOIN public.passage_chapters AS chapter
      ON (chapter.owner_id, chapter.set_id, chapter.atom)
       = (read.set_owner, read.set_id, read.atom)
    JOIN public.passages AS window_row
      ON (window_row.owner_id, window_row.set_id, window_row.atom)
       = (chapter.owner_id, chapter.set_id, chapter.atom)
    WHERE int8range(window_row.start_offset, window_row.end_offset::bigint + 1)
          <@ read.stretches
  )
  SELECT eligible.book_id, eligible.atom, eligible.start_offset, eligible.end_offset,
         (eligible.meaning <=> passage_door.meaning)::double precision AS distance
  FROM eligible
  ORDER BY distance, eligible.book_id, eligible.atom, eligible.start_offset
  LIMIT LEAST(GREATEST(COALESCE(passage_door.want, 0), 0), 60)
$$;

-- EXECUTE is granted to the tenant role alone by the role script (app/hosted/tenant/grants.py,
-- scripts/hosted_roles.py), as the story door's is.
REVOKE ALL ON FUNCTION passage_shelf(UUID[], TEXT, TEXT) FROM PUBLIC;
REVOKE ALL ON FUNCTION passage_door(UUID[], TEXT, TEXT, HALFVEC, INTEGER) FROM PUBLIC;
