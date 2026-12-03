#!/usr/bin/env python3
"""B2: import the pipeline JSON files into the dev Postgres database.

Reads the same files the pipeline uses and upserts them into the `tvna` schema:

    data/reference/areas.json          -> tvna.areas
    data/places/<place_id>.json        -> tvna.places + tvna.place_aliases + tvna.photos
    data/clips/<clip_id>.json          -> tvna.clips + tvna.clip_fields
    data/clips/duplicates/*.json       -> same, when its clip_id does not collide with an active clip

Safe to run twice: rows are upserted, and a parent's child rows (aliases, photos,
clip_fields) are replaced from the file. It never deletes a place or a clip.

The JSON files stay the source of truth. The database never mints an ID: clip_id
and place_id are whatever the pipeline wrote.

Usage:
    source .venv/bin/activate
    python db/import_dev.py --dry-run     # read + validate only, no connection
    python db/import_dev.py               # import into DATABASE_URL from .env

Options:
    --database-url URL   default: DATABASE_URL from .env
    --migrations-dir DIR default: db/migrations (numbered .sql files, applied once each, in order)
    --clips-dir DIR      default: data/clips
    --places-dir DIR     default: data/places
    --areas FILE         default: data/reference/areas.json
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
    AREAS_FILE,
    CLIPS_DIR,
    ENV_FILE,
    PLACES_DIR,
    as_list,
    connect_db,
    database_url,
    load_json,
    text_or_none,
)

MIGRATIONS_DIR = Path(__file__).resolve().parent / "migrations"


class ImportProblem(Exception):
    """The files cannot be imported as they are. The message says which file and what to fix."""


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


def read_places(folder: Path) -> list:
    """(path, place) for every place file. A file is named after its place_id."""
    rows = []
    for path in sorted(Path(folder).glob("*.json")):
        data = load_json(path)
        if not isinstance(data, dict):
            raise ImportProblem(f"{path}: a place file must be a JSON object")
        if data.get("place_id") != path.stem:
            raise ImportProblem(f"{path}: its place_id must be the file name ({path.stem})")
        rows.append((path, data))
    return rows


def read_clips(folder: Path) -> tuple:
    """(path, clip) for every clip file, active first, then duplicates/.
    A file whose clip_id is already used is skipped (an old archived copy can share the kept clip's id)."""
    rows, skipped, seen = [], [], set()
    paths = sorted(Path(folder).glob("*.json")) + sorted((Path(folder) / "duplicates").glob("*.json"))
    for path in paths:
        data = load_json(path)
        if not isinstance(data, dict):
            raise ImportProblem(f"{path}: a clip file must be a JSON object")
        clip_id = text_or_none(data.get("clip_id")) or path.stem
        if clip_id in seen:
            skipped.append((path, clip_id))
            continue
        data = dict(data, clip_id=clip_id)
        seen.add(clip_id)
        rows.append((path, data))
    return rows, skipped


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
            text_or_none(field.get("category")),
            text_or_none(field.get("sub_category")),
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


def validate(places: list, clips: list, areas: list) -> None:
    """Every linked value must exist: area -> areas.json, clip_fields.place_id -> a place file.
    Raise ImportProblem listing every problem, so one run shows them all."""
    if not isinstance(areas, list) or not all(
            isinstance(a, dict) and text_or_none(a.get("district")) and text_or_none(a.get("district_km"))
            for a in areas):
        raise ImportProblem(f"{AREAS_FILE}: must be a list of {{district, district_km}} objects")
    districts = {a["district"] for a in areas}
    place_ids = {place["place_id"] for _, place in places}
    problems = []

    for path, place in places:
        area = text_or_none(place.get("area"))
        if area and area not in districts:
            problems.append(f"{path}: area {area!r} is not a district in {AREAS_FILE.name}")
        photos = place.get("photos")
        if photos is not None and not isinstance(photos, list):
            problems.append(f'{path}: "photos" must be a list or null')

    clip_ids = {clip["clip_id"] for _, clip in clips}
    for path, clip in clips:
        duplicate_of = text_or_none(clip.get("duplicate_of"))
        if duplicate_of and duplicate_of not in clip_ids:
            problems.append(f"{path}: duplicate_of {duplicate_of!r} has no clip file")
        for field in field_rows(clip):
            place_id, area = field[2], field[8]
            if place_id and place_id not in place_ids:
                problems.append(f"{path}: place_id {place_id!r} has no file in the places folder")
            if area and area not in districts:
                problems.append(f"{path}: area {area!r} is not a district in {AREAS_FILE.name}")

    if problems:
        raise ImportProblem("\n".join(problems))


AREAS_SQL = """
INSERT INTO tvna.areas (district, district_km)
VALUES (%s, %s)
ON CONFLICT (district) DO UPDATE SET district_km = EXCLUDED.district_km
"""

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
    clip_id, position, place_id, place_name, place_name_alt, category, sub_category,
    price_range, area, area_description, google_maps_url, opening_hours, speaker_opinion,
    menu_items, completeness, missing_fields, verification_status, cleaned_by, cleaner_note,
    notes, confidence, missing_reasons, evidence_text, segment_ids, flags
) VALUES (
    %s, %s, %s, %s, %s::text[], %s, %s, %s, %s, %s, %s, %s, %s,
    %s::text[], %s, %s::text[], %s, %s, %s, %s, %s::jsonb, %s::jsonb, %s, %s::int[], %s::text[]
)
ON CONFLICT (clip_id, position) DO UPDATE SET
    place_id = EXCLUDED.place_id,
    place_name = EXCLUDED.place_name,
    place_name_alt = EXCLUDED.place_name_alt,
    category = EXCLUDED.category,
    sub_category = EXCLUDED.sub_category,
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


def import_all(conn, areas: list, places: list, clips: list, migrations_dir: Path = MIGRATIONS_DIR) -> dict:
    """Apply pending migrations, then upsert everything in one transaction. The caller commits."""
    cur = conn.cursor()
    migrated = apply_migrations(cur, migrations_dir)

    for area in areas:
        cur.execute(AREAS_SQL, (area["district"], area["district_km"]))

    counts = {"migrations": migrated, "areas": len(areas), "places": len(places), "aliases": 0, "photos": 0,
              "clips": len(clips), "clip_fields": 0}
    for _, place in places:
        cur.execute(PLACES_SQL, place_row(place))
        aliases, photos = alias_rows(place), photo_rows(place)
        cur.execute("DELETE FROM tvna.place_aliases WHERE place_id = %s", (place["place_id"],))
        cur.execute("DELETE FROM tvna.photos WHERE place_id = %s", (place["place_id"],))
        if aliases:
            cur.executemany(ALIASES_SQL, aliases)
        if photos:
            cur.executemany(PHOTOS_SQL, photos)
        counts["aliases"] += len(aliases)
        counts["photos"] += len(photos)

    for _, clip in clips:
        cur.execute(CLIPS_SQL, clip_row(clip))

    for _, clip in clips:
        rows = field_rows(clip)
        if rows:
            cur.executemany(FIELDS_SQL, rows)
        cur.execute("DELETE FROM tvna.clip_fields WHERE clip_id = %s AND position >= %s",
                    (clip["clip_id"], len(rows)))
        counts["clip_fields"] += len(rows)

    return counts


def main():
    ap = argparse.ArgumentParser(description="Import the TVNA JSON files into the dev database (B2).")
    ap.add_argument("--database-url", default=None, help="default: DATABASE_URL from .env")
    ap.add_argument("--migrations-dir", type=Path, default=MIGRATIONS_DIR)
    ap.add_argument("--clips-dir", type=Path, default=CLIPS_DIR)
    ap.add_argument("--places-dir", type=Path, default=PLACES_DIR)
    ap.add_argument("--areas", type=Path, default=AREAS_FILE)
    ap.add_argument("--dry-run", action="store_true", help="read and validate only; do not connect")
    args = ap.parse_args()

    load_dotenv(ENV_FILE)

    try:
        areas = load_json(args.areas)
        places = read_places(args.places_dir)
        clips, skipped = read_clips(args.clips_dir)
        validate(places, clips, areas)
    except (OSError, ValueError, ImportProblem) as e:
        sys.exit(f"Can't import: {e}\nNothing changed.")

    for path, clip_id in skipped:
        print(f"skipped {path}: clip_id {clip_id} is already used by an active clip")

    if args.dry_run:
        fields = sum(len(field_rows(clip)) for _, clip in clips)
        photos = sum(len(photo_rows(place)) for _, place in places)
        aliases = sum(len(alias_rows(place)) for _, place in places)
        print(f"Would import: {len(areas)} areas, {len(places)} places "
              f"({aliases} aliases, {photos} photos), {len(clips)} clips, {fields} clip fields.")
        print("Dry run: no connection, nothing changed.")
        return

    url = database_url(args.database_url)
    try:
        with connect_db(url) as conn:
            counts = import_all(conn, areas, places, clips, args.migrations_dir)
    except (psycopg.Error, OSError) as e:
        sys.exit(f"Database error: {e}\nNothing changed (the transaction rolled back).")

    print(f"Imported into {url.split('@')[-1]}:")
    print(f"  migrations applied: {', '.join(counts['migrations']) or 'none (up to date)'}")
    print(f"  {counts['areas']} areas, {counts['places']} places "
          f"({counts['aliases']} aliases, {counts['photos']} photos)")
    print(f"  {counts['clips']} clips, {counts['clip_fields']} clip fields")
    print("Done. Safe to run again: the same files give the same rows.")


if __name__ == "__main__":
    main()
