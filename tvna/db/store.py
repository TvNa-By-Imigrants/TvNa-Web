"""Clip and place stores: load and save clips and places in the dev database as the same dict the JSON files use.

A stage keeps working on a clip dict (templates/tvna_clip_template.json shape) or a place dict
(templates/tvna_places_template.json shape); only where the dict is read from and written to changes.
The row mapping is the one tvna/db/import_dev.py already uses.

Read-back rules (the database cannot keep every file detail):
  - "fields" is a list only when stage 4 has run (an extraction value is set), else null. So
    null = stage 4 not run, [] = run and found no places, as in the files.
  - an empty menu_items comes back as null (the template's value); other empty lists stay [].
  - source.cover_url keeps "" ("not saved yet, try again") apart from null ("TikTok has no cover"):
    stage 2 relies on the difference.
Places: a blank or repeated alias, a photo with no url, and "" for a text value are not kept
("" comes back as null); a missing photos/aliases list comes back as [].
"""
import contextlib

from psycopg.rows import dict_row
from psycopg.types.json import Jsonb

from tvna.db.import_dev import (
    ALIASES_SQL, CLIPS_SQL, FIELDS_SQL, PHOTOS_SQL, PLACES_SQL, alias_rows, clip_row, field_rows, photo_rows,
    place_row,
)
from tvna.common import name_key, text_or_none

CLIP_COLUMNS = (
    "clip_id", "audio_file", "source_url", "source_video_id", "source_platform", "source_creator",
    "source_caption", "source_cover_url", "source_posted_at", "source_collected_at",
    "stt_tool", "stt_model", "stt_settings", "stt_transcript", "ground_truth",
    "extraction_method", "extraction_model", "extraction_prompt_version", "duplicate_of", "notes",
)
# Columns a read can leave out. A clip read with fewer columns is a PartialClip: it must never be saved.
LIST_CLIP_COLUMNS = tuple(n for n in CLIP_COLUMNS if n not in ("stt_settings", "stt_transcript", "ground_truth"))
VIEW_CLIP_COLUMNS = tuple(n for n in CLIP_COLUMNS if n not in ("stt_settings", "ground_truth", "source_cover_url"))
EDIT_CLIP_COLUMNS = ("clip_id", "duplicate_of", "extraction_method", "extraction_model", "extraction_prompt_version")
BUILD_CLIP_COLUMNS = ("clip_id", "source_creator", "source_url", "source_cover_url", "extraction_method",
                      "extraction_model", "extraction_prompt_version", "duplicate_of")
FIELD_COLUMNS = (
    "clip_id", "position", "place_id", "place_name", "place_name_alt", "category",
    "price_range", "area", "area_description", "google_maps_url", "opening_hours", "speaker_opinion",
    "menu_items", "completeness", "missing_fields", "verification_status", "cleaned_by", "cleaner_note",
    "notes", "confidence", "missing_reasons", "evidence_text", "segment_ids", "flags",
)
LIST_FIELD_COLUMNS = tuple(n for n in FIELD_COLUMNS
                           if n not in ("confidence", "missing_reasons", "segment_ids", "evidence_text"))
BUILD_FIELD_COLUMNS = ("clip_id", "position", "place_id", "place_name", "verification_status", "speaker_opinion",
                       "category", "price_range", "area", "area_description", "opening_hours", "menu_items")
# The cast each clip_fields column needs in an UPDATE (the others take the value as it is).
FIELD_CASTS = {"place_name_alt": "text[]", "category": "text[]", "menu_items": "text[]", "missing_fields": "text[]",
               "confidence": "jsonb", "missing_reasons": "jsonb", "segment_ids": "int[]", "flags": "text[]"}
PLACE_COLUMNS = ("place_id", "place_name", "area", "google_maps_url")
PHOTO_COLUMNS = ("place_id", "position", "url", "source", "credit", "sha256")
FINAL_LIST_COLUMNS = ("category", "price_range", "area_description", "opening_hours", "menu_items")
FINAL_COLUMNS = ("place_id", "place_name", "area", "google_maps_url", "popularity",
                 *FINAL_LIST_COLUMNS, "photos", "mentions")
# Stage 6 refreshes these three on every publish. The other 8 columns (place_name, area, google_maps_url and the
# five lists) belong to the team once a row exists (the Compare box), so a later publish keeps them.
FINAL_REFRESH_COLUMNS = ("popularity", "photos", "mentions")
FINAL_REFRESH_INDEX = tuple(FINAL_COLUMNS.index(c) for c in FINAL_REFRESH_COLUMNS)
# The 8 team-owned fields the Compare box saves: three text columns, then the five lists.
FINAL_TEAM_SCALARS = ("place_name", "area", "google_maps_url")
FINAL_TEAM_COLUMNS = (*FINAL_TEAM_SCALARS, *FINAL_LIST_COLUMNS)
_FINAL_SET = ", ".join([f"{c} = %s" for c in FINAL_TEAM_SCALARS]
                       + [f"{c} = %s::text[]" for c in FINAL_LIST_COLUMNS])
# Saves only the 8 team columns and bumps published_at. The caller holds a FOR UPDATE lock and has already checked
# published_at, so the WHERE is on place_id alone.
FINAL_UPDATE_SQL = f"""
UPDATE tvna.final_dataset SET {_FINAL_SET}, published_at = now()
WHERE place_id = %s
RETURNING {", ".join(FINAL_COLUMNS)}, published_at
"""
# On conflict this overwrites every column, so callers must pass a row that already has the team fields they want kept.
# replace() does: plan_changes merges the stored team fields into the row before it is written here.
FINAL_SQL = f"""
INSERT INTO tvna.final_dataset ({", ".join(FINAL_COLUMNS)})
VALUES (%s, %s, %s, %s, %s, %s::text[], %s::text[], %s::text[], %s::text[], %s::text[], %s, %s)
ON CONFLICT (place_id) DO UPDATE SET
    {", ".join(f"{c} = EXCLUDED.{c}" for c in FINAL_COLUMNS[1:])},
    published_at = now()
"""


def _day(value):
    return value.isoformat() if value else None


class PartialClip(dict):
    """A clip read without some columns (the missing ones are null). Fine to show or build from; saving it would
    erase what was left out, so the store refuses."""


def field_from_row(row: dict) -> dict:
    """A clip.fields[] item, keys in the place template's order."""
    return {
        "place_id": row["place_id"],
        "place_name": row["place_name"],
        "place_name_alt": list(row["place_name_alt"] or []),
        "category": list(row["category"] or []) or None,
        "price_range": row["price_range"],
        "area": row["area"],
        "area_description": row["area_description"],
        "google_maps_url": row["google_maps_url"],
        "opening_hours": row["opening_hours"],
        "speaker_opinion": row["speaker_opinion"],
        "menu_items": list(row["menu_items"] or []) or None,
        "completeness": None if row["completeness"] is None else float(row["completeness"]),
        "missing_fields": list(row["missing_fields"] or []),
        "verification_status": row["verification_status"],
        "cleaned_by": row["cleaned_by"],
        "cleaner_note": row["cleaner_note"],
        "notes": row["notes"],
        "confidence": row["confidence"] or {},
        "missing_reasons": row["missing_reasons"] or {},
        "evidence_text": row["evidence_text"],
        "segment_ids": list(row["segment_ids"] or []),
        "flags": list(row["flags"] or []),
    }


def clip_from_rows(row: dict, fields: list) -> dict:
    """One clips row + its clip_fields rows (in position order) -> the clip dict."""
    extraction = None
    if any(row[k] is not None for k in ("extraction_method", "extraction_model", "extraction_prompt_version")):
        extraction = {"method": row["extraction_method"], "model": row["extraction_model"],
                      "prompt_version": row["extraction_prompt_version"]}
    clip = {
        "clip_id": row["clip_id"],
        "audio_file": row["audio_file"],
        "source": {
            "url": row["source_url"], "video_id": row["source_video_id"], "platform": row["source_platform"],
            "creator": row["source_creator"], "caption": row["source_caption"],
            "cover_url": row["source_cover_url"], "posted_at": _day(row["source_posted_at"]),
            "collected_at": _day(row["source_collected_at"]),
        },
        "stt": {"tool": row["stt_tool"], "model": row["stt_model"], "settings": row["stt_settings"],
                "transcript": row["stt_transcript"]},
        "ground_truth": row["ground_truth"],
        "extraction": extraction,
        "fields": [field_from_row(f) for f in fields] if extraction is not None else None,
        "notes": row["notes"],
    }
    if row["duplicate_of"]:
        clip["duplicate_of"] = row["duplicate_of"]
    return clip


def write_clip(cur, clip: dict) -> None:
    """Upsert the clip, then make its clip_fields rows match clip["fields"]. The caller commits."""
    if isinstance(clip, PartialClip):
        raise ValueError(f"{clip.get('clip_id')} was read without some columns; saving it would erase them")
    cur.execute(CLIPS_SQL, clip_row(clip))
    rows = field_rows(clip)
    if rows:
        cur.executemany(FIELDS_SQL, rows)
    cur.execute("DELETE FROM tvna.clip_fields WHERE clip_id = %s AND position >= %s",
                (clip["clip_id"], len(rows)))


def write_field_changes(cur, clip_id: str, changes: dict) -> None:
    """Update only the given columns of the clip's places. `changes` = {position (0 = first): {column: value}}, values
    as the clip dict holds them (converted like write_clip does). The clips row is not touched. The caller commits."""
    for position, values in changes.items():
        if not values:
            continue
        unknown = set(values) - set(FIELD_COLUMNS[2:])
        if unknown:
            raise ValueError(f"{clip_id}: not a clip_fields column: {sorted(unknown)}")
        row = field_rows({"clip_id": clip_id, "fields": [values]})[0]
        names = sorted(values, key=FIELD_COLUMNS.index)
        sets = ", ".join(f"{n} = %s{'::' + FIELD_CASTS[n] if n in FIELD_CASTS else ''}" for n in names)
        cur.execute(f"UPDATE tvna.clip_fields SET {sets} WHERE clip_id = %s AND position = %s",
                    (*(row[FIELD_COLUMNS.index(n)] for n in names), clip_id, position))


def place_from_rows(row: dict, aliases: list, photos: list) -> dict:
    """One places row + its place_aliases and photos rows (in position order) -> the place dict."""
    return {
        "place_id": row["place_id"],
        "place_name": row["place_name"],
        "aliases": [a["alias"] for a in aliases],
        "area": row["area"],
        "google_maps_url": row["google_maps_url"],
        "photos": [{"url": p["url"], "source": p["source"], "credit": p["credit"], "sha256": p["sha256"]}
                   for p in photos],
    }


def write_place(cur, place: dict) -> None:
    """Upsert the place, then make its aliases and photos match the dict. The caller commits."""
    cur.execute(PLACES_SQL, place_row(place))
    cur.execute("DELETE FROM tvna.place_aliases WHERE place_id = %s", (place["place_id"],))
    cur.execute("DELETE FROM tvna.photos WHERE place_id = %s", (place["place_id"],))
    aliases, photos = alias_rows(place), photo_rows(place)
    if aliases:
        cur.executemany(ALIASES_SQL, aliases)
    if photos:
        cur.executemany(PHOTOS_SQL, photos)


class DbStore:
    """Clips in tvna.clips / tvna.clip_fields. Every call is its own transaction."""

    def __init__(self, conn):
        self.conn = conn

    def _clips(self, where: str = "", params: tuple = (), clip_columns=CLIP_COLUMNS, field_columns=FIELD_COLUMNS) -> list:
        # the fields come inside the clip row (JSON), so one query = one round trip
        columns = ", ".join(f"c.{n}" for n in clip_columns)
        field_select = ", ".join(field_columns)
        with self.conn.cursor(row_factory=dict_row) as cur:
            cur.execute(
                f"SELECT {columns}, COALESCE((SELECT jsonb_agg(to_jsonb(f) ORDER BY f.position) FROM "
                f"(SELECT {field_select} FROM tvna.clip_fields WHERE clip_id = c.clip_id) f), '[]') AS field_rows "
                f"FROM tvna.clips c {where} ORDER BY c.clip_id", params)
            clips = cur.fetchall()
        partial = (clip_columns, field_columns) != (CLIP_COLUMNS, FIELD_COLUMNS)
        made = [clip_from_rows({**dict.fromkeys(CLIP_COLUMNS), **c},
                               [{**dict.fromkeys(FIELD_COLUMNS), **f} for f in c["field_rows"]]) for c in clips]
        return [PartialClip(c) for c in made] if partial else made

    def get(self, clip_id: str):
        """The clip dict, or None when there is no such clip."""
        found = self._clips("WHERE clip_id = %s", (clip_id,))
        return found[0] if found else None

    def all(self) -> list:
        return self._clips()

    def all_small(self) -> list:
        """What the clip list shows and checks: no transcript, stt_settings, ground_truth, and in each place no
        confidence, missing_reasons, segment_ids or evidence_text (null). A PartialClip: never save it."""
        return self._clips(clip_columns=LIST_CLIP_COLUMNS, field_columns=LIST_FIELD_COLUMNS)

    def _for_build(self, where: str = "", params: tuple = ()) -> list:
        return self._clips(where, params, BUILD_CLIP_COLUMNS, BUILD_FIELD_COLUMNS)

    def all_for_build(self) -> list:
        """What stage 6 and the preview join to the places: creator, video and cover links, and per place only the
        id, name, status, opinion and the 6 list fields. A PartialClip: never save it."""
        return self._for_build()

    def get_for_build(self, clip_id: str):
        found = self._for_build("WHERE clip_id = %s", (clip_id,))
        return found[0] if found else None

    def get_for_view(self, clip_id: str):
        """What the open clip page shows: the whole clip except stt_settings, ground_truth and the cover link (null).
        A PartialClip: never save it."""
        found = self._clips("WHERE clip_id = %s", (clip_id,), VIEW_CLIP_COLUMNS)
        return found[0] if found else None

    def all_for_edit(self) -> list:
        """get_for_edit for every clip (what matching needs). A PartialClip: never save it."""
        return self._clips(clip_columns=EDIT_CLIP_COLUMNS)

    def get_for_edit(self, clip_id: str):
        """What a field save needs: the clip id, duplicate_of, the extraction and every place with all its columns (no
        transcript, caption or links). A PartialClip: never save it with save(), use save_fields()."""
        found = self._clips("WHERE clip_id = %s", (clip_id,), EDIT_CLIP_COLUMNS)
        return found[0] if found else None

    def save_fields(self, clip_id: str, changes: dict) -> None:
        """Save only the changed columns of the clip's places (see write_field_changes), in one round trip."""
        with self.conn.transaction(), self.conn.pipeline(), self.conn.cursor() as cur:
            write_field_changes(cur, clip_id, changes)

    def find_by_video(self, video_id: str):
        """The clip_id that already holds this TikTok video, or None."""
        with self.conn.cursor() as cur:
            cur.execute("SELECT clip_id FROM tvna.clips WHERE source_video_id = %s ORDER BY clip_id LIMIT 1",
                        (video_id,))
            row = cur.fetchone()
        return row[0] if row else None

    def save(self, clip: dict) -> None:
        with self.conn.transaction(), self.conn.pipeline(), self.conn.cursor() as cur:
            write_clip(cur, clip)


class PlaceStore:
    """Places in tvna.places / place_aliases / photos. Every call is its own transaction."""

    def __init__(self, conn):
        self.conn = conn

    def _places(self, where: str = "", params: tuple = ()) -> list:
        # aliases and photos come inside the place row (JSON), so one query = one round trip
        child = ("COALESCE((SELECT jsonb_agg(to_jsonb(t) ORDER BY t.position) FROM tvna.{table} t "
                 "WHERE t.place_id = p.place_id), '[]')")
        with self.conn.cursor(row_factory=dict_row) as cur:
            cur.execute(f"SELECT p.*, {child.format(table='place_aliases')} AS alias_rows, "
                        f"{child.format(table='photos')} AS photo_rows FROM tvna.places p {where} ORDER BY p.place_id",
                        params)
            places = cur.fetchall()
        return [place_from_rows(p, p["alias_rows"], p["photo_rows"]) for p in places]

    def get(self, place_id: str):
        """The place dict, or None when there is no such place."""
        found = self._places("WHERE place_id = %s", (place_id,))
        return found[0] if found else None

    def all(self) -> list:
        return self._places()

    def find_by_name(self, name) -> list:
        """place_ids whose name or any alias is the same name after name_key (case, spaces, punctuation ignored)."""
        key = name_key(name)
        if not key:
            return []
        return [p["place_id"] for p in self._places()
                if key in {name_key(n) for n in [p["place_name"], *p["aliases"]]}]

    def save(self, place: dict) -> None:
        with self.conn.transaction(), self.conn.pipeline(), self.conn.cursor() as cur:
            write_place(cur, place)


def final_row(record: dict) -> tuple:
    """One stage 6 record -> the tvna.final_dataset values, in FINAL_COLUMNS order. A text value that is "" or missing
    is null; a missing list is []. A mention keeps only clip_id and speaker_opinion (the rest is read from tvna.clips)."""
    photos = [{"url": p.get("url"), "source": text_or_none(p.get("source")), "credit": text_or_none(p.get("credit"))}
              for p in record.get("photos") or []]
    mentions = [{"clip_id": m["clip_id"], "speaker_opinion": text_or_none(m.get("speaker_opinion"))}
                for m in record.get("mentions") or []]
    return (record["place_id"], text_or_none(record.get("place_name")), text_or_none(record.get("area")),
            text_or_none(record.get("google_maps_url")), int(record.get("popularity") or 0),
            *(list(record.get(k) or []) for k in FINAL_LIST_COLUMNS), photos, mentions)


def final_display(row: dict) -> dict:
    """A tvna.final_dataset row read back (dict_row, FINAL_COLUMNS + published_at) -> the dict the review app shows:
    the 8 team fields, popularity, photos, mentions, and published_at as an ISO string (the Compare box's version
    guard). A missing list comes back as []."""
    out = {c: row[c] for c in FINAL_COLUMNS}
    for c in FINAL_LIST_COLUMNS:
        out[c] = list(row[c] or [])
    out["photos"] = list(row["photos"] or [])
    out["mentions"] = list(row["mentions"] or [])
    out["published_at"] = row["published_at"].isoformat() if row["published_at"] else None
    return out


def plan_changes(existing: dict, records: list) -> tuple:
    """(rows to write, place_ids to delete, unchanged count). `existing` = {place_id: stored row as final_row gives it}.
    A place with no row yet is built from the clips. A place that already has a row keeps its 8 team fields; only
    popularity, photos and mentions are refreshed from the clips, and that row is written only when one of the three
    changed. Stored places not in `records` are deleted."""
    to_write, unchanged, seen = [], 0, set()
    for record in records:
        place_id = record["place_id"]
        seen.add(place_id)
        fresh = final_row(record)
        stored = existing.get(place_id)
        if stored is None:
            to_write.append(fresh)
            continue
        target = list(stored)
        for i in FINAL_REFRESH_INDEX:
            target[i] = fresh[i]
        target = tuple(target)
        if target == stored:
            unchanged += 1
        else:
            to_write.append(target)
    return to_write, sorted(set(existing) - seen), unchanged


class FinalDatasetStore:
    """The published places in tvna.final_dataset. replace() is one transaction."""

    def __init__(self, conn):
        self.conn = conn

    def replace(self, records: list, prune: bool = True) -> dict:
        """Make the table match the stage 6 records: add new places, refresh an existing row's popularity/photos/
        mentions while keeping its 8 team fields (published_at moves only for rows written), delete places no longer
        published (only when prune; a per-clip publish deletes nothing). Returns the counts."""
        with self.conn.transaction(), self.conn.cursor() as cur:
            cur.execute(f"SELECT {', '.join(FINAL_COLUMNS)} FROM tvna.final_dataset")
            existing = {row[0]: tuple(row) for row in cur.fetchall()}
            to_write, to_delete, unchanged = plan_changes(existing, records)
            if not prune:
                to_delete = []
            for row in to_write:
                cur.execute(FINAL_SQL, (*row[:10], Jsonb(row[10]), Jsonb(row[11])))
            if to_delete:
                cur.execute("DELETE FROM tvna.final_dataset WHERE place_id = ANY(%s)", (to_delete,))
        added = sum(1 for row in to_write if row[0] not in existing)
        return {"added": added, "changed": len(to_write) - added, "removed": len(to_delete), "unchanged": unchanged}

    def get(self, place_id: str):
        """The published row as final_display() gives it (8 team fields + popularity/photos/mentions + published_at),
        or None when there is no such row. The Compare box reads the place's published values from here."""
        with self.conn.cursor(row_factory=dict_row) as cur:
            cur.execute(f"SELECT {', '.join(FINAL_COLUMNS)}, published_at FROM tvna.final_dataset WHERE place_id = %s",
                        (place_id,))
            row = cur.fetchone()
        return final_display(row) if row else None

    def published_mentions(self) -> set:
        """(place_id, clip_id) for every mention in a published row: the clips already on the website."""
        with self.conn.cursor() as cur:
            cur.execute("SELECT place_id, jsonb_path_query_array(mentions, '$[*].clip_id') FROM tvna.final_dataset")
            return {(place_id, clip_id) for place_id, clip_ids in cur.fetchall() for clip_id in clip_ids or []
                    if isinstance(clip_id, str)}

    def update_team_fields(self, place_id: str, fields: dict, expected_published_at):
        """Save the 8 team-owned fields of one row, guarded by published_at (the value get() handed the team). One
        transaction; only the 8 columns and published_at change. A text value that is "" or missing is stored null,
        a missing list []. Returns:
          ("ok", row)        the saved row as final_display() gives it;
          ("stale", now_at)  the row changed since the team read it (its current published_at);
          ("missing", None)  there is no such row."""
        values = [text_or_none(fields.get(c)) for c in FINAL_TEAM_SCALARS]
        values += [list(fields.get(c) or []) for c in FINAL_LIST_COLUMNS]
        with self.conn.transaction(), self.conn.cursor(row_factory=dict_row) as cur:
            cur.execute("SELECT published_at FROM tvna.final_dataset WHERE place_id = %s FOR UPDATE", (place_id,))
            current = cur.fetchone()
            if current is None:
                return ("missing", None)
            current_at = current["published_at"].isoformat() if current["published_at"] else None
            if current_at != expected_published_at:
                return ("stale", current_at)
            cur.execute(FINAL_UPDATE_SQL, (*values, place_id))
            return ("ok", final_display(cur.fetchone()))


@contextlib.contextmanager
def _autocommit_store(connect, store_class):
    """One dev-DB connection (connect() opens it); each save commits on its own (autocommit), like writing a file did."""
    with connect() as conn:
        conn.autocommit = True
        yield store_class(conn)


def clip_store(connect):
    return _autocommit_store(connect, DbStore)


def place_store(connect):
    return _autocommit_store(connect, PlaceStore)
