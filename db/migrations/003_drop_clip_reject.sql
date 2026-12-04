-- Undo 002: clip-level reject was replaced by rejecting places with a note.
ALTER TABLE tvna.clips DROP COLUMN IF EXISTS rejected_at;
ALTER TABLE tvna.clips DROP COLUMN IF EXISTS reject_reason;
