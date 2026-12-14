-- 0057 renamed the tables. PostgreSQL keeps the former names on their
-- foreign keys and checks. Rename in place without dropping any protection.
SET LOCAL lock_timeout = '5s';
ALTER TABLE polar_events RENAME CONSTRAINT paddle_events_owner_id_fkey TO polar_events_owner_id_fkey;
ALTER TABLE polar_events RENAME CONSTRAINT paddle_events_outcome_check TO polar_events_outcome_check;
ALTER TABLE polar_checkouts RENAME CONSTRAINT paddle_checkouts_owner_id_fkey TO polar_checkouts_owner_id_fkey;
ALTER TABLE polar_checkouts RENAME CONSTRAINT paddle_checkouts_token_digest_check TO polar_checkouts_token_digest_check;
ALTER TABLE polar_checkouts RENAME CONSTRAINT paddle_checkouts_check TO polar_checkouts_check;
ALTER TABLE polar_checkouts RENAME CONSTRAINT paddle_checkouts_check1 TO polar_checkouts_check1;
