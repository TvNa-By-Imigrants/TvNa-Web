#!/usr/bin/env python3
"""Apply the pending SQL migrations to the dev Postgres database.

The .sql files in db/migrations are applied once each, in version order, and recorded in
tvna.schema_migrations. A change to an existing table goes in a NEW numbered file: an
applied file is never run again.

The JSON import this script used to do was removed on 2026-12-05: the dev DB is the
source of truth, so re-importing old files would overwrite what the team changed in the
review app. The row mapping below (row functions + INSERT statements) stays here because
db/store.py uses it to save clips and places.

Usage:
    source .venv/bin/activate
    python db/import_dev.py --dry-run     # list the migration files, no connection
    python db/import_dev.py               # apply the pending ones to DATABASE_URL from .env

Options:
    --database-url URL   default: DATABASE_URL from .env
    --migrations-dir DIR default: db/migrations (numbered .sql files, applied once each, in order)
"""
import argparse
import sys
from datetime import date
from pathlib import Path

import psycopg
from dotenv import load_dotenv
from psycopg.types.json import Jsonb

PIPE = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(PIPE))

from tvna_common import (  # noqa: E402
    ENV_FILE,
    as_list,
    category_list,
    connect_db,
    database_url,
    text_or_none,
)

MIGRATIONS_DIR = Path(__file__).resolve().parent / "migrations"


class ImportProblem(Exception):
    """A clip or place cannot be mapped to its database row. The message says which value and what to fix."""


def texts(value) -> list:
    """A text[] value: drop null/empty/non-text entries, keep the order."""
    return [v for v in as_list(value) if isinstance(v, str) and v.strip()]


def ints(value) -> list:
    """An int[] value: drop null/non-integer entries, keep the order."""
    return [v for v in as_list(value) if isinstance(v, int) and not isinstance(v, bool)]


def number_or_none(value):
    """A numeric value, or None for null / a value typed by hand."""
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    return float(value)


def date_or_none(value):
    """An ISO date (YYYY-MM-DD) as a date, or None. Raises ValueError for another shape."""
    text = text_or_none(value)
    if not text:
        return None
    return date.fromisoformat(text)


def json_object(value) -> Jsonb:
    """A jsonb object; null or a value that is not an object -> {}."""
    return Jsonb(value if isinstance(value, dict) else {})


def cover_url_or_none(value):
    """A cover link, or None when there is none. "" is kept: it means "not saved yet, try again",
    unlike None, which means TikTok has no cover for this video (see stage 2)."""
    return value if value == "" else text_or_none(value)


def place_row(place: dict) -> tuple:
    return (
        place["place_id"],
        text_or_none(place.get("place_name")),
        text_or_none(place.get("area")),
        text_or_none(place.get("google_maps_url")),
    )


def alias_rows(place: dict) -> list:
    rows, seen = [], set()
    for alias in texts(place.get("aliases")):
        if alias not in seen:
            seen.add(alias)
            rows.append((place["place_id"], alias, len(rows)))
    return rows


def photo_rows(place: dict) -> list:
    rows = []
    for photo in as_list(place.get("photos")):
        if not isinstance(photo, dict):
            continue
        url = text_or_none(photo.get("url"))
        if not url:
            continue
        rows.append((place["place_id"], len(rows), url,
                     text_or_none(photo.get("source")), text_or_none(photo.get("credit")),
                     text_or_none(photo.get("sha256"))))
    return rows


def clip_row(clip: dict) -> tuple:
    source = clip.get("source") if isinstance(clip.get("source"), dict) else {}
    stt = clip.get("stt") if isinstance(clip.get("stt"), dict) else {}
    extraction = clip.get("extraction") if isinstance(clip.get("extraction"), dict) else {}
    return (
        clip["clip_id"],
        text_or_none(clip.get("audio_file")),
        text_or_none(source.get("url")),
        text_or_none(source.get("video_id")),
        text_or_none(source.get("platform")),
        text_or_none(source.get("creator")),
        text_or_none(source.get("caption")),
        cover_url_or_none(source.get("cover_url")),
        date_or_none(source.get("posted_at")),
        date_or_none(source.get("collected_at")),
        text_or_none(stt.get("tool")),
        text_or_none(stt.get("model")),
        text_or_none(stt.get("settings")),
        text_or_none(stt.get("transcript")),
        text_or_none(clip.get("ground_truth")),
        text_or_none(extraction.get("method")),
        text_or_none(extraction.get("model")),
        text_or_none(extraction.get("prompt_version")),
        text_or_none(clip.get("duplicate_of")),
        text_or_none(clip.get("notes")),
    )


def field_rows(clip: dict) -> list:
    """One row per place in clip["fields"], in file order. null fields -> no rows."""
    fields = clip.get("fields")
    if fields is None:
        return []
    if not isinstance(fields, list):
        raise ImportProblem(f'{clip["clip_id"]}: "fields" must be a list or null')
    rows = []
    for field in fields:
        if not isinstance(field, dict):
            raise ImportProblem(f'{clip["clip_id"]}: every item in "fields" must be an object')
        rows.append((
            clip["clip_id"],
            len(rows),
            text_or_none(field.get("place_id")),
            text_or_none(field.get("place_name")),
            texts(field.get("place_name_alt")),
            texts(category_list(field.get("category"))),
            text_or_none(field.get("price_range")),
            text_or_none(field.get("area")),
            text_or_none(field.get("area_description")),
            text_or_none(field.get("google_maps_url")),
            text_or_none(field.get("opening_hours")),
            text_or_none(field.get("speaker_opinion")),
            texts(field.get("menu_items")),
            number_or_none(field.get("completeness")),
            texts(field.get("missing_fields")),
            text_or_none(field.get("verification_status")),
            text_or_none(field.get("cleaned_by")),
            text_or_none(field.get("cleaner_note")),
            text_or_none(field.get("notes")),
            json_object(field.get("confidence")),
            json_object(field.get("missing_reasons")),
            text_or_none(field.get("evidence_text")),
            ints(field.get("segment_ids")),
            texts(field.get("flags")),
        ))
    return rows


PLACES_SQL = """
INSERT INTO tvna.places (place_id, place_name, area, google_maps_url)
VALUES (%s, %s, %s, %s)
ON CONFLICT (place_id) DO UPDATE SET
    place_name = EXCLUDED.place_name,
    area = EXCLUDED.area,
    google_maps_url = EXCLUDED.google_maps_url
"""

ALIASES_SQL = "INSERT INTO tvna.place_aliases (place_id, alias, position) VALUES (%s, %s, %s)"

PHOTOS_SQL = """
INSERT INTO tvna.photos (place_id, position, url, source, credit, sha256)
VALUES (%s, %s, %s, %s, %s, %s)
"""

CLIPS_SQL = """
INSERT INTO tvna.clips (
    clip_id, audio_file, source_url, source_video_id, source_platform, source_creator,
    source_caption, source_cover_url, source_posted_at, source_collected_at,
    stt_tool, stt_model, stt_settings, stt_transcript, ground_truth,
    extraction_method, extraction_model, extraction_prompt_version, duplicate_of, notes
) VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
ON CONFLICT (clip_id) DO UPDATE SET
    audio_file = EXCLUDED.audio_file,
    source_url = EXCLUDED.source_url,
    source_video_id = EXCLUDED.source_video_id,
    source_platform = EXCLUDED.source_platform,
    source_creator = EXCLUDED.source_creator,
    source_caption = EXCLUDED.source_caption,
    source_cover_url = EXCLUDED.source_cover_url,
    source_posted_at = EXCLUDED.source_posted_at,
    source_collected_at = EXCLUDED.source_collected_at,
    stt_tool = EXCLUDED.stt_tool,
    stt_model = EXCLUDED.stt_model,
    stt_settings = EXCLUDED.stt_settings,
    stt_transcript = EXCLUDED.stt_transcript,
    ground_truth = EXCLUDED.ground_truth,
    extraction_method = EXCLUDED.extraction_method,
    extraction_model = EXCLUDED.extraction_model,
    extraction_prompt_version = EXCLUDED.extraction_prompt_version,
    duplicate_of = EXCLUDED.duplicate_of,
    notes = EXCLUDED.notes
"""

FIELDS_SQL = """
INSERT INTO tvna.clip_fields (
    clip_id, position, place_id, place_name, place_name_alt, category,
    price_range, area, area_description, google_maps_url, opening_hours, speaker_opinion,
    menu_items, completeness, missing_fields, verification_status, cleaned_by, cleaner_note,
    notes, confidence, missing_reasons, evidence_text, segment_ids, flags
) VALUES (
    %s, %s, %s, %s, %s::text[], %s::text[], %s, %s, %s, %s, %s, %s, %s::text[],
    %s, %s::text[], %s, %s, %s, %s, %s::jsonb, %s::jsonb, %s, %s::int[], %s::text[]
)
ON CONFLICT (clip_id, position) DO UPDATE SET
    place_id = EXCLUDED.place_id,
    place_name = EXCLUDED.place_name,
    place_name_alt = EXCLUDED.place_name_alt,
    category = EXCLUDED.category,
    price_range = EXCLUDED.price_range,
    area = EXCLUDED.area,
    area_description = EXCLUDED.area_description,
    google_maps_url = EXCLUDED.google_maps_url,
    opening_hours = EXCLUDED.opening_hours,
    speaker_opinion = EXCLUDED.speaker_opinion,
    menu_items = EXCLUDED.menu_items,
    completeness = EXCLUDED.completeness,
    missing_fields = EXCLUDED.missing_fields,
    verification_status = EXCLUDED.verification_status,
    cleaned_by = EXCLUDED.cleaned_by,
    cleaner_note = EXCLUDED.cleaner_note,
    notes = EXCLUDED.notes,
    confidence = EXCLUDED.confidence,
    missing_reasons = EXCLUDED.missing_reasons,
    evidence_text = EXCLUDED.evidence_text,
    segment_ids = EXCLUDED.segment_ids,
    flags = EXCLUDED.flags
"""


def migration_files(folder: Path) -> list:
    """The .sql files in version order (001_..., 002_...)."""
    return sorted(Path(folder).glob("*.sql"))


def pending_migrations(files: list, applied: set) -> list:
    """The files whose name (without .sql) has not been applied yet, in order."""
    return [f for f in files if f.stem not in applied]


def apply_migrations(cur, folder: Path) -> list:
    """Run every migration not yet recorded in tvna.schema_migrations; return the versions applied.
    A change to an existing table goes in a NEW numbered file: an applied file is never run again."""
    cur.execute("CREATE SCHEMA IF NOT EXISTS tvna")
    cur.execute("CREATE TABLE IF NOT EXISTS tvna.schema_migrations "
                "(version text PRIMARY KEY, applied_at timestamptz NOT NULL DEFAULT now())")
    cur.execute("SELECT version FROM tvna.schema_migrations")
    applied = {row[0] for row in cur.fetchall()}
    done = []
    for path in pending_migrations(migration_files(folder), applied):
        cur.execute(path.read_text(encoding="utf-8"))
        cur.execute("INSERT INTO tvna.schema_migrations (version) VALUES (%s)", (path.stem,))
        done.append(path.stem)
    return done


def main():
    ap = argparse.ArgumentParser(description="Apply the pending migrations to the dev database.")
    ap.add_argument("--database-url", default=None, help="default: DATABASE_URL from .env")
    ap.add_argument("--migrations-dir", type=Path, default=MIGRATIONS_DIR)
    ap.add_argument("--dry-run", action="store_true", help="list the migration files only; do not connect")
    args = ap.parse_args()

    load_dotenv(ENV_FILE)

    files = migration_files(args.migrations_dir)
    if args.dry_run:
        print(f"{len(files)} migration file{'s' if len(files) != 1 else ''}: "
              + ", ".join(p.name for p in files))
        print("Dry run: no connection, nothing changed.")
        return

    url = database_url(args.database_url)
    try:
        with connect_db(url) as conn:
            done = apply_migrations(conn.cursor(), args.migrations_dir)
    except (psycopg.Error, OSError) as e:
        sys.exit(f"Database error: {e}\nNothing changed (the transaction rolled back).")

    print(f"Migrations on {url.split('@')[-1]}:")
    print(f"  applied: {', '.join(done) or 'none (up to date)'}")
    print("Done. Safe to run again: an applied file never runs twice.")


if __name__ == "__main__":
    main()
