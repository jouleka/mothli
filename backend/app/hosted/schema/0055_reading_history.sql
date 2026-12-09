-- ADR 0059: a reader's history from other reading apps. A row is a record that the reader knows a
-- book, not a book; the file it came from is never kept. public_id is the only id a URL carries.
--
-- The same book is the same (owner_id, title_key, author_key), keyed as local mode keys it; the
-- same highlight is the same (owner_id, entry_id, fingerprint). The link to the reader's own copy
-- is shelf_book_id, never book_id: removing a book from the shelf unlinks the entry and never
-- erases it, and an owner table with a book_id column is one the book's removal erases or keeps.
-- No foreign key to books: books are soft-deleted, so ON DELETE would never fire.
--
-- Two new tables: nothing existing is rewritten and no row is written for any reader. The purge
-- finds them by their owner_id like every owner table, marks before entries by foreign key.
CREATE TABLE history_entries (
  owner_id       UUID NOT NULL REFERENCES users(id) ON DELETE CASCADE,
  entry_id       BIGINT GENERATED ALWAYS AS IDENTITY,
  public_id      UUID NOT NULL DEFAULT gen_random_uuid(),
  title_key      TEXT NOT NULL CHECK (length(title_key) BETWEEN 1 AND 200),
  author_key     TEXT NOT NULL CHECK (length(author_key) <= 100),
  title          TEXT NOT NULL CHECK (length(title) BETWEEN 1 AND 500),
  author         TEXT NOT NULL DEFAULT '' CHECK (length(author) <= 300),
  search_text    TEXT NOT NULL CHECK (length(search_text) <= 2000),
  isbn           TEXT CHECK (isbn ~ '^([0-9]{9}[0-9X]|[0-9]{13})$'),
  status         TEXT CHECK (status IN ('read', 'reading', 'want', 'abandoned')),
  -- Never NUMERIC: a Decimal prints "rated 4.50" in the home chat's prompt.
  rating         DOUBLE PRECISION CHECK (rating > 0 AND rating <= 5),
  finished_on    DATE,
  added_on       DATE,
  review         TEXT CHECK (length(review) BETWEEN 1 AND 20000),
  sources        TEXT[] NOT NULL CHECK (cardinality(sources) BETWEEN 1 AND 8 AND sources <@
                   ARRAY['goodreads','storygraph','kindle','libby','readwise','koreader','calibre','other']),
  classic_id     TEXT CHECK (length(classic_id) BETWEEN 1 AND 40),
  shelf_book_id  UUID,
  created_at     TIMESTAMPTZ NOT NULL DEFAULT now(),
  PRIMARY KEY (owner_id, entry_id),
  UNIQUE (owner_id, public_id),
  UNIQUE (owner_id, title_key, author_key)
);
CREATE INDEX ix_history_entries_owner_newest
  ON history_entries (owner_id, (COALESCE(finished_on, added_on)) DESC NULLS LAST, entry_id DESC);
CREATE INDEX ix_history_entries_owner_status ON history_entries (owner_id, status);

-- A reader's highlights and notes from other apps. Never updated: a re-import adds what is new.
CREATE TABLE history_marks (
  owner_id     UUID NOT NULL REFERENCES users(id) ON DELETE CASCADE,
  mark_id      BIGINT GENERATED ALWAYS AS IDENTITY,
  entry_id     BIGINT NOT NULL,
  fingerprint  TEXT NOT NULL CHECK (fingerprint ~ '^[0-9a-f]{32}$'),
  text         TEXT NOT NULL CHECK (length(text) <= 8000),
  note         TEXT CHECK (length(note) BETWEEN 1 AND 8000),
  location     TEXT CHECK (length(location) <= 80),
  position     DOUBLE PRECISION CHECK (position >= 0 AND position <= 1e9),
  made_at      TEXT CHECK (made_at ~ '^[0-9T:.Z+-]{1,40}$'),
  source       TEXT NOT NULL CHECK (source IN
                 ('goodreads','storygraph','kindle','libby','readwise','koreader','calibre','other')),
  -- A passage short enough to greet the reader with on the history page.
  glimpse      BOOLEAN GENERATED ALWAYS AS (char_length(text) BETWEEN 40 AND 360) STORED,
  PRIMARY KEY (owner_id, mark_id),
  UNIQUE (owner_id, entry_id, fingerprint),
  FOREIGN KEY (owner_id, entry_id) REFERENCES history_entries (owner_id, entry_id) ON DELETE CASCADE,
  CHECK (text <> '' OR note IS NOT NULL)
);
CREATE INDEX ix_history_marks_owner_entry ON history_marks (owner_id, entry_id, position, mark_id);
CREATE INDEX ix_history_marks_owner_glimpse ON history_marks (owner_id, mark_id) WHERE glimpse;

ALTER TABLE history_entries ENABLE ROW LEVEL SECURITY;
ALTER TABLE history_entries FORCE ROW LEVEL SECURITY;
CREATE POLICY history_entries_owner_isolation ON history_entries
  USING (owner_id = app_current_owner_id())
  WITH CHECK (owner_id = app_current_owner_id());

ALTER TABLE history_marks ENABLE ROW LEVEL SECURITY;
ALTER TABLE history_marks FORCE ROW LEVEL SECURITY;
CREATE POLICY history_marks_owner_isolation ON history_marks
  USING (owner_id = app_current_owner_id())
  WITH CHECK (owner_id = app_current_owner_id());
