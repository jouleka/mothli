-- Only a private mark made on a reached chapter beyond the contiguous read counter
-- needs an exception. Existing marks keep the old visibility rule (ADR 0035).
ALTER TABLE highlights ADD COLUMN visible_epoch bigint CHECK (visible_epoch >= 0);
ALTER TABLE annotations ADD COLUMN visible_epoch bigint CHECK (visible_epoch >= 0);
ALTER TABLE bookmarks ADD COLUMN visible_epoch bigint CHECK (visible_epoch >= 0);
