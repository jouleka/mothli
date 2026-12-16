-- Private, source-free anchors inherit the turn's owner, RLS, deletion and lifetime.
-- Nullable, no backfill. Older code ignores them, so a code rollback can retain them.
SET LOCAL lock_timeout = '5s';

ALTER TABLE conversation_turns ADD COLUMN passage_refs JSONB
  CHECK (passage_refs IS NULL OR (
    role = 'assistant' AND jsonb_typeof(passage_refs) = 'array'
    AND jsonb_array_length(passage_refs) BETWEEN 1 AND 2));
