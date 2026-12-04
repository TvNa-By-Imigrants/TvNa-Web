-- Clip category becomes a list (an old single text becomes a one-item list); sub_category is removed.
ALTER TABLE tvna.clip_fields ALTER COLUMN category TYPE text[]
    USING CASE WHEN category IS NULL THEN '{}'::text[] ELSE ARRAY[category] END;
ALTER TABLE tvna.clip_fields ALTER COLUMN category SET DEFAULT '{}';
ALTER TABLE tvna.clip_fields ALTER COLUMN category SET NOT NULL;
ALTER TABLE tvna.clip_fields DROP COLUMN IF EXISTS sub_category;
