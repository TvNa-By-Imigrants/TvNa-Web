# Database Plan

## Overview

Two Postgres databases on the same VPS (`15.204.112.214:5433`), both run by a friend in Docker containers.

| DB | Purpose | Who connects | Status |
|----|---------|-------------|--------|
| `tvna-research` (dev) | Full pipeline data, review app source of truth | Pipeline team | **Active — work here first** |
| prod DB (separate container) | Website-facing subset only | Public website | Later — waiting on prod credentials |

**Current focus: dev DB (Track B).** Track A (prod upsert/prune) starts when friend sends prod credentials.

**Progress:** B0 ✅ · B1 ✅ · B2 ✅ (2026-12-03) · **B3 next** · B4 later · Track A blocked on prod credentials.

---

## IDs

All IDs are **generated locally** in the pipeline — no database sequences, no DB coordination needed.

| Object | Format | Example |
|--------|--------|---------|
| Clip | `PP-<uuid4 hex>` | `PP-2145edf141a74d14b35a9f9c76909bec` |
| Place | `tvna_p_<uuid4 hex>` | `tvna_p_3b706cf3294c47da8c35015cf4939689` |

The same ID travels: **local file → dev DB → prod DB → website**. The DB only stores what the pipeline gives it.

---

## Production DB — 3 tables

The website reads only these three tables. Everything else stays in dev.

### `areas`
| Column | Type | Notes |
|--------|------|-------|
| `district` | `text` PRIMARY KEY | From `data/reference/areas.json` |
| `district_km` | `text` | Khmer name |

### `clips`
| Column | Type | Notes |
|--------|------|-------|
| `clip_id` | `text` PRIMARY KEY | `PP-<uuid hex>` |
| `creator` | `text` | TikTok handle |
| `video_url` | `text` | TikTok video URL |
| `cover_url` | `text` | Cloudinary URL |

Clips are "mention-backing only" — they exist here so `final_dataset.mentions` can reference them. No pipeline data (transcript, fields, etc.) goes into prod.

### `final_dataset`
| Column | Type | Notes |
|--------|------|-------|
| `place_id` | `text` PRIMARY KEY | `tvna_p_<uuid hex>` |
| `place_name` | `text` | |
| `area` | `text` | FK → `areas(district)` |
| `google_maps_url` | `text` | |
| `popularity` | `int` | Count of unique clips that mention the place |
| `category` | `text[]` | GIN-indexed, website can filter |
| `price_range` | `text[]` | |
| `area_description` | `text[]` | |
| `opening_hours` | `text[]` | |
| `menu_items` | `text[]` | |
| `photos` | `jsonb` | Array of `{url, source, credit}` — Cloudinary URLs only |
| `mentions` | `jsonb` | Array of `{clip_id, speaker_opinion}` — `clip_id` refs `clips` |
| `published_at` | `timestamptz` | Set on insert and when the row's content changes; a re-run that changes nothing keeps it |

**Images are in Cloudinary, not Postgres.** All `photos[].url` and `clips.cover_url` values are `https://res.cloudinary.com/...` URLs.

---

## Production refresh — Publish only

Production data only changes when a team member clicks **Publish** in the review app. The pipeline never writes to prod automatically.

Publish flow:
1. Stage 6 builds the verified places, writes `tvna.final_dataset` in the dev DB (one transaction, step 2 of the move, 2026-12-05) and `data/results/final_dataset.json`.
2. `stage7_publish_prod.py` reads that file and runs one transaction:
   - Upsert `areas`
   - Upsert `clips` (derived from `mentions[].clip_id` + creator/video_url/cover_url)
   - Upsert `final_dataset`
   - Prune places and clips no longer in the snapshot
3. The review app Publish button calls stage 6 then stage 7 (behind `PROD_DATABASE_URL` being set).

---

## Development DB — full relational schema (Track B, active)

The dev DB holds the whole pipeline. It lives in a dedicated `tvna` schema on `tvna-research` to avoid collisions with other research projects on that server.

Tables (built in B1):

| Table | Key columns |
|-------|-------------|
| `tvna.areas` | `district` PK, `district_km` |
| `tvna.clips` | `clip_id` PK, `audio_file`, `source.*`, `stt.*`, `duplicate_of` |
| `tvna.clip_fields` | `id` PK, `clip_id` FK, `place_id` FK (nullable), `place_name`, scalar fields |
| `tvna.places` | `place_id` PK, `place_name`, `area` FK, `google_maps_url` |
| `tvna.place_aliases` | `place_id` FK, `alias` |
| `tvna.photos` | `place_id` FK, `url`, `source`, `credit`, `sha256` |
| `tvna.final_dataset` | `place_id` PK, `area` FK, `popularity`, five `text[]` fields, `photos`/`mentions` jsonb, `published_at` (added 2026-12-05, migration 005) |

Array fields (`segment_ids`, `menu_items`, `missing_fields`, etc.) stored as `int[]` / `text[]`. `gemini_answers/` stays as files only — not imported into the DB.

Track B steps (active):
- **B0 — ✅ Done 2026-12-03.** Connected to `tvna-research`, created the `tvna` schema.
- **B1 — ✅ Done 2026-12-03.** `db/migrations/001_initial.sql`: the six tables below, rerunnable.
- **B2 — ✅ Done 2026-12-03.** `db/import_dev.py`: imports the current JSON files, safe to run twice. (The import was removed 2026-12-05: the script now applies migrations only — see the decisions entry for that date.)
- **B3** — Next. Review app reads from dev DB (behind a flag, falls back to files if DB not configured).
- **B4** — Review app writes to dev DB. IDs stay locally generated; DB never mints IDs.

### Run the migrations

```bash
source .venv/bin/activate
python db/import_dev.py --dry-run   # list the migration files, no connection
python db/import_dev.py             # apply the pending ones
```

`DATABASE_URL` comes from `.env`. Each numbered file in `db/migrations` runs once, in
order, and is recorded in `tvna.schema_migrations`; a second run applies nothing. The
JSON import that used to run here was removed 2026-12-05: the dev DB is the source of
truth now, so old files must not overwrite what the review app saved.

Check the result:

```bash
python - <<'EOF'
import os, psycopg
from dotenv import load_dotenv
load_dotenv(".env")
with psycopg.connect(os.environ["DATABASE_URL"]) as conn:
    for table in ("areas", "places", "place_aliases", "photos", "clips", "clip_fields", "final_dataset"):
        print(table, conn.execute(f"SELECT count(*) FROM tvna.{table}").fetchone()[0])
EOF
```

Notes:
- **Dev DB state 2026-12-05:** `005_final_dataset.sql` applied here; `tvna.final_dataset` exists (13 columns, GIN on `category`) and is empty until stage 6 writes it (step 2). The dev DB already had an applied `005_add_clip_fields_sub_category` (file gone); version names only need to be unique, so two `005_*` are fine.
- **Dev DB state 2026-12-03:** the six `tvna` tables exist, but `tvna.schema_migrations` is absent (left as is by choice). The next `python db/import_dev.py` creates it and re-runs 001 (rerunnable). The 6 pre-fresh-start clips and 2 places were removed from the dev DB; only the new batch clip `PP-bfc138f1…` remains. `areas` keeps the 14 districts.
- `data/results/final_dataset.json` is the stage 6 output. The published rows now also
  live in `tvna.final_dataset` (migration 005, 2026-12-05); stage 6 writes the table since
  2026-12-05 (step 2; not yet run on the dev DB), and the review app reads "published" from it in step 3. The
  JSON file stays as an optional export. In the table a mention is slim (`clip_id`, `speaker_opinion`); the website
  query (step 4) joins `mentions[].clip_id` to `tvna.clips` for creator, video link and cover. The JSON keeps the
  full mention.
- `data/gemini_answers/` stays files only, as planned.

### B0 check (done)

The connection check used on 2026-12-03:

```bash
source .venv/bin/activate
python - <<'EOF'
import os, psycopg
from dotenv import load_dotenv
load_dotenv(".env")
with psycopg.connect(os.environ["DATABASE_URL"]) as conn:
    conn.execute("CREATE SCHEMA IF NOT EXISTS tvna")
    conn.commit()
    print("connected, schema ready")
EOF
```

`load_dotenv()` must be given `.env` here: in a `python -` heredoc it cannot find the
file by itself.

---

## Connection strings

```
# .env  (never commit)
DATABASE_URL=postgresql://research_admin:<password>@15.204.112.214:5433/tvna-research
PROD_DATABASE_URL=  # not yet received from friend
```

The real password is in `.env` only, never in git. `@` in a password is encoded as
`%40` in the URL.

---

## Blockers

| Blocker | Blocks |
|---------|--------|
| Prod DB credentials not yet received from friend | All of Track A |
