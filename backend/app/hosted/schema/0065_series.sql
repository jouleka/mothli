-- ADR 0065: the reader's own lists of books that belong together, in reading order, and their word
-- on who in a book is the one met in an earlier volume. Nothing about a book's story is kept here.
SET LOCAL lock_timeout = '5s';

-- What the file says of its own series ({"name", "number"}), shown to the reader as a question.
-- Nullable, no backfill; cleared when the reader answers no and when the book is removed.
ALTER TABLE books ADD COLUMN series_hint JSONB
  CHECK (series_hint IS NULL OR jsonb_typeof(series_hint) = 'object');

CREATE TABLE series (
  owner_id UUID NOT NULL REFERENCES users(id) ON DELETE CASCADE,
  id UUID NOT NULL DEFAULT gen_random_uuid(),
  name TEXT NOT NULL CHECK (length(name) BETWEEN 1 AND 120),
  revision INTEGER NOT NULL DEFAULT 1 CHECK (revision > 0),
  created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
  PRIMARY KEY (owner_id, id)
);

CREATE TABLE series_books (
  owner_id UUID NOT NULL,
  book_id UUID NOT NULL,
  book_incarnation UUID NOT NULL,
  series_id UUID NOT NULL,
  position INTEGER NOT NULL CHECK (position >= 0),
  number INTEGER CHECK (number BETWEEN 0 AND 999),
  PRIMARY KEY (owner_id, book_id),
  UNIQUE (owner_id, series_id, position),
  FOREIGN KEY (owner_id, series_id) REFERENCES series(owner_id, id) ON DELETE CASCADE,
  FOREIGN KEY (owner_id, book_id, book_incarnation)
    REFERENCES books(owner_id, id, incarnation) ON DELETE CASCADE
);

CREATE TABLE series_links (
  owner_id UUID NOT NULL,
  book_id UUID NOT NULL,
  book_incarnation UUID NOT NULL,
  entity_id TEXT NOT NULL CHECK (length(entity_id) BETWEEN 1 AND 64),
  earlier_id UUID NOT NULL,
  earlier_entity TEXT NOT NULL CHECK (length(earlier_entity) BETWEEN 1 AND 64),
  same BOOLEAN NOT NULL,
  atom INTEGER NOT NULL CHECK (atom >= 0),
  PRIMARY KEY (owner_id, book_id, entity_id, earlier_id),
  FOREIGN KEY (owner_id, book_id, book_incarnation)
    REFERENCES books(owner_id, id, incarnation) ON DELETE CASCADE
);

ALTER TABLE series ENABLE ROW LEVEL SECURITY;
ALTER TABLE series FORCE ROW LEVEL SECURITY;
CREATE POLICY series_owner_isolation ON series
  USING (owner_id = app_current_owner_id()) WITH CHECK (owner_id = app_current_owner_id());
ALTER TABLE series_books ENABLE ROW LEVEL SECURITY;
ALTER TABLE series_books FORCE ROW LEVEL SECURITY;
CREATE POLICY series_books_owner_isolation ON series_books
  USING (owner_id = app_current_owner_id()) WITH CHECK (owner_id = app_current_owner_id());
ALTER TABLE series_links ENABLE ROW LEVEL SECURITY;
ALTER TABLE series_links FORCE ROW LEVEL SECURITY;
CREATE POLICY series_links_owner_isolation ON series_links
  USING (owner_id = app_current_owner_id()) WITH CHECK (owner_id = app_current_owner_id());
