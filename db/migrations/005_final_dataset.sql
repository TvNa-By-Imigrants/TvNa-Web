-- The published dataset gets its own table, so every laptop sees the same "published" state.
-- Stage 6 writes it in one transaction (upsert, then delete the places no longer published);
-- the review app and the website read it from here. final_dataset.json stays only as an export.
CREATE TABLE IF NOT EXISTS tvna.final_dataset (
    place_id         text PRIMARY KEY,
    place_name       text,
    area             text REFERENCES tvna.areas (district),
    google_maps_url  text,
    popularity       int  NOT NULL DEFAULT 0,
    category         text[] NOT NULL DEFAULT '{}',
    price_range      text[] NOT NULL DEFAULT '{}',
    area_description text[] NOT NULL DEFAULT '{}',
    opening_hours    text[] NOT NULL DEFAULT '{}',
    menu_items       text[] NOT NULL DEFAULT '{}',
    photos           jsonb  NOT NULL DEFAULT '[]'::jsonb,
    mentions         jsonb  NOT NULL DEFAULT '[]'::jsonb,
    published_at     timestamptz NOT NULL DEFAULT now()
);

CREATE INDEX IF NOT EXISTS final_dataset_category_idx ON tvna.final_dataset USING GIN (category);
