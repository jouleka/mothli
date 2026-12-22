-- ADR 0066: the one book in which a reader who never had a plan may see the cast and the story so
-- far, and the last chapter shown there (the book's third, as an ordinal). Chosen by the reader,
-- once: the tenant role may add the row and never change or remove it, and it stays when the book
-- is removed (so no foreign key to it). It goes with the account.
--
-- A new table: no row is written for anybody, and nothing reads it for the screens while
-- HOSTED_FREE_TASTE is off.
SET LOCAL lock_timeout = '5s';

CREATE TABLE reader_tastes (
  owner_id   UUID PRIMARY KEY REFERENCES users(id) ON DELETE CASCADE,
  book_id    UUID NOT NULL,
  through    INTEGER NOT NULL CHECK (through > 0),
  started_at TIMESTAMPTZ NOT NULL DEFAULT now()
);

ALTER TABLE reader_tastes ENABLE ROW LEVEL SECURITY;
ALTER TABLE reader_tastes FORCE ROW LEVEL SECURITY;
CREATE POLICY reader_tastes_owner_isolation ON reader_tastes
  USING (owner_id = app_current_owner_id())
  WITH CHECK (owner_id = app_current_owner_id());
