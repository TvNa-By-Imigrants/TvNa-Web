# Database Plan

## Overview

> **Local development/testing update (2026-12-04):** the default setup is now
> `docker compose up --build`, defined in `docker-compose.yml`, with an `app`
> service and a local `db` service.
> Host-side scripts use `DATABASE_URL` at `127.0.0.1:5434`; the app container
> overrides it to `db:5432`. The Compose database has its own persistent volume,
> is initialized with the existing schema and Phnom Penh districts, and starts
> empty of clips/places. It is not synchronized with `tvna-research` or other
> teammates. The remote database described below is not used by default.

Two Postgres databases on the same VPS (`15.204.112.214:5433`), both run by a friend in Docker containers.

| DB | Purpose | Who connects | Status |
|----|---------|-------------|--------|
| `tvna-research` (dev) | Previous shared dev database | Pipeline team | **Not used by the local Compose default** |
| prod DB (separate container) | Website-facing subset only | Public website | Later — waiting on prod credentials |

**Current local focus:** test against the Compose `db` service. The previous remote Track B database remains separate. Track A (prod upsert/prune) starts when friend sends prod credentials.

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

**Images are in Cloudinary, not Postgres.** All `photos[].url` and `clips.cover_url` values are `https://res.cloudinary.com/...` URLs.

---

## Production refresh — Publish only

Production data only changes when a team member clicks **Publish** in the review app. The pipeline never writes to prod automatically.

Publish flow:
1. Stage 6 builds `data/results/final_dataset.json` (verified places only).
2. `stage7_publish_prod.py` reads that file and runs one transaction:
   - Upsert `areas`
   - Upsert `clips` (derived from `mentions[].clip_id` + creator/video_url/cover_url)
   - Upsert `final_dataset`
   - Prune places and clips no longer in the snapshot
3. The review app Publish button calls stage 6 then stage 7 (behind `PROD_DATABASE_URL` being set).

---

## Development DB — full relational schema (Track B)

The schema below is used by the local Compose database. The previous shared `tvna-research` instance also used a dedicated `tvna` schema to avoid collisions with other research projects on that server.

Tables (built in B1):

| Table | Key columns |
|-------|-------------|
| `tvna.areas` | `district` PK, `district_km` |
| `tvna.clips` | `clip_id` PK, `audio_file`, `source.*`, `stt.*`, `duplicate_of` |
| `tvna.clip_fields` | `id` PK, `clip_id` FK, `place_id` FK (nullable), `place_name`, scalar fields |
| `tvna.places` | `place_id` PK, `place_name`, `area` FK, `google_maps_url` |
| `tvna.place_aliases` | `place_id` FK, `alias` |
| `tvna.photos` | `place_id` FK, `url`, `source`, `credit`, `sha256` |

Array fields (`segment_ids`, `menu_items`, `missing_fields`, etc.) stored as `int[]` / `text[]`. `gemini_answers/` stays as files only — not imported into the DB.

Track B steps (historical status of the remote database):
- **B0 — ✅ Done 2026-12-03.** Connected to `tvna-research`, created the `tvna` schema.
- **B1 — ✅ Done 2026-12-03.** `db/migrations/001_initial.sql`: the six tables below, rerunnable.
- **B2 — ✅ Done 2026-12-03.** `db/import_dev.py`: imports the current JSON files, safe to run twice.
- **B3** — Next. Review app reads from dev DB (behind a flag, falls back to files if DB not configured).
- **B4** — Review app writes to dev DB. IDs stay locally generated; DB never mints IDs.

### Run B0–B2

```bash
source .venv/bin/activate
python db/import_dev.py --dry-run   # read + validate only, no connection
python db/import_dev.py             # create/refresh the schema and import
```

`DATABASE_URL` comes from `.env`. The importer never deletes a place or a clip. It
upserts places/clips and replaces each parent's child rows (aliases, photos,
`clip_fields`) from the file.

Check the result:

```bash
python - <<'EOF'
import os, psycopg
from dotenv import load_dotenv
load_dotenv(".env")
with psycopg.connect(os.environ["DATABASE_URL"]) as conn:
    for table in ("areas", "places", "place_aliases", "photos", "clips", "clip_fields"):
        print(table, conn.execute(f"SELECT count(*) FROM tvna.{table}").fetchone()[0])
EOF
```

Notes:
- **Dev DB state 2026-12-03:** the six `tvna` tables exist, but `tvna.schema_migrations` is absent (left as is by choice). The next `python db/import_dev.py` creates it and re-runs 001 (rerunnable). The 6 pre-fresh-start clips and 2 places were removed from the dev DB; only the new batch clip `PP-bfc138f1…` remains. `areas` keeps the 14 districts.
- `data/clips/duplicates/` is imported only when its `clip_id` is unique. The archived
  copy `PP-36c4e240eaac4d06bc7330074ae16d6a.json` shares its `clip_id` with the kept
  clip, so the importer skips it with a message.
- `data/results/final_dataset.json` is not in the six dev tables yet. It is the
  stage 6 output; B3 will decide whether the published snapshot needs its own table
  or stays a file fallback.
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

The default local `.env` connection is:

```
DATABASE_URL=postgresql://tvna:tvna_dev@127.0.0.1:5434/tvna_web_dev
```

Inside Compose, the app uses the service hostname `db` and port `5432`; Compose
sets that URL for the container. `DB_PORT` changes the host-side port.

```
# Previous shared remote DB (not the local Compose default)
DATABASE_URL=postgresql://research_admin:<password>@15.204.112.214:5433/tvna-research
```

The real password is in `.env` only, never in git. `@` in a password is encoded as
`%40` in the URL.

---

## Blockers

| Blocker | Blocks |
|---------|--------|
| Prod DB credentials not yet received from friend | All of Track A |
