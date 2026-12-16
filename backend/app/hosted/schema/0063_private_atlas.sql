-- These ids refer to the shared edition, but a reader never needs privileges
-- on that edition. Only ids resolved in the same bounded view are accepted.
SET LOCAL lock_timeout = '5s';

CREATE TABLE atlas_entries (
  owner_id UUID NOT NULL,
  book_id UUID NOT NULL,
  book_incarnation UUID NOT NULL,
  position_epoch BIGINT NOT NULL CHECK (position_epoch >= 0),
  first_id TEXT NOT NULL CHECK (length(first_id) BETWEEN 1 AND 64),
  second_id TEXT NOT NULL CHECK (length(second_id) <= 64 AND second_id <> first_id),
  atom INTEGER NOT NULL CHECK (atom > 0),
  source_offset INTEGER NOT NULL CHECK (source_offset >= 0),
  revision BIGINT NOT NULL CHECK (revision BETWEEN 1 AND 9007199254740991),
  ranges JSONB NOT NULL CHECK (jsonb_typeof(ranges) = 'object'),
  fields JSONB NOT NULL CHECK (jsonb_typeof(fields) = 'object'),
  PRIMARY KEY (owner_id, book_id, book_incarnation, position_epoch,
               first_id, second_id, atom, source_offset, revision),
  FOREIGN KEY (owner_id, book_id, book_incarnation)
    REFERENCES reading_state(owner_id, book_id, book_incarnation) ON DELETE CASCADE
);
ALTER TABLE atlas_entries ENABLE ROW LEVEL SECURITY;
ALTER TABLE atlas_entries FORCE ROW LEVEL SECURITY;
CREATE POLICY atlas_entries_owner_isolation ON atlas_entries
  USING (owner_id = app_current_owner_id())
  WITH CHECK (owner_id = app_current_owner_id());
