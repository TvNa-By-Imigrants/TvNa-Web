"""Clip store: load and save clips in the dev database as the same dict the JSON files use.

A stage keeps working on a clip dict (templates/tvna_clip_template.json shape); only where the dict
is read from and written to changes. The row mapping is the one db/import_dev.py already uses.

Read-back rules (the database cannot keep every file detail):
  - "fields" is a list only when stage 4 has run (an extraction value is set), else null. So
    null = stage 4 not run, [] = run and found no places, as in the files.
  - an empty menu_items comes back as null (the template's value); other empty lists stay [].
  - source.cover_url keeps "" ("not saved yet, try again") apart from null ("TikTok has no cover"):
    stage 2 relies on the difference.
"""
import contextlib
import sys
from pathlib import Path

from psycopg.rows import dict_row

sys.path.insert(0, str(Path(__file__).resolve().parent))
from import_dev import CLIPS_SQL, FIELDS_SQL, clip_row, field_rows  # noqa: E402

CLIP_COLUMNS = (
    "clip_id", "audio_file", "source_url", "source_video_id", "source_platform", "source_creator",
    "source_caption", "source_cover_url", "source_posted_at", "source_collected_at",
    "stt_tool", "stt_model", "stt_settings", "stt_transcript", "ground_truth",
    "extraction_method", "extraction_model", "extraction_prompt_version", "duplicate_of", "notes",
)
FIELD_COLUMNS = (
    "clip_id", "position", "place_id", "place_name", "place_name_alt", "category", "sub_category",
    "price_range", "area", "area_description", "google_maps_url", "opening_hours", "speaker_opinion",
    "menu_items", "completeness", "missing_fields", "verification_status", "cleaned_by", "cleaner_note",
    "notes", "confidence", "missing_reasons", "evidence_text", "segment_ids", "flags",
)


def _day(value):
    return value.isoformat() if value else None


def field_from_row(row: dict) -> dict:
    """A clip.fields[] item, keys in the place template's order."""
    return {
        "place_id": row["place_id"],
        "place_name": row["place_name"],
        "place_name_alt": list(row["place_name_alt"] or []),
        "category": row["category"],
        "sub_category": row["sub_category"],
        "price_range": row["price_range"],
        "area": row["area"],
        "area_description": row["area_description"],
        "google_maps_url": row["google_maps_url"],
        "opening_hours": row["opening_hours"],
        "speaker_opinion": row["speaker_opinion"],
        "menu_items": list(row["menu_items"]) or None,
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
    cur.execute(CLIPS_SQL, clip_row(clip))
    rows = field_rows(clip)
    if rows:
        cur.executemany(FIELDS_SQL, rows)
    cur.execute("DELETE FROM tvna.clip_fields WHERE clip_id = %s AND position >= %s",
                (clip["clip_id"], len(rows)))


class DbStore:
    """Clips in tvna.clips / tvna.clip_fields. Every call is its own transaction."""

    def __init__(self, conn):
        self.conn = conn

    def _clips(self, where: str = "", params: tuple = ()) -> list:
        with self.conn.cursor(row_factory=dict_row) as cur:
            cur.execute(f"SELECT * FROM tvna.clips {where} ORDER BY clip_id", params)
            clips = cur.fetchall()
            if not clips:
                return []
            cur.execute("SELECT * FROM tvna.clip_fields WHERE clip_id = ANY(%s) ORDER BY clip_id, position",
                        ([c["clip_id"] for c in clips],))
            by_clip = {}
            for f in cur.fetchall():
                by_clip.setdefault(f["clip_id"], []).append(f)
        return [clip_from_rows(c, by_clip.get(c["clip_id"], [])) for c in clips]

    def get(self, clip_id: str):
        """The clip dict, or None when there is no such clip."""
        found = self._clips("WHERE clip_id = %s", (clip_id,))
        return found[0] if found else None

    def all(self) -> list:
        return self._clips()

    def find_by_video(self, video_id: str):
        """The clip_id that already holds this TikTok video, or None."""
        with self.conn.cursor() as cur:
            cur.execute("SELECT clip_id FROM tvna.clips WHERE source_video_id = %s ORDER BY clip_id LIMIT 1",
                        (video_id,))
            row = cur.fetchone()
        return row[0] if row else None

    def save(self, clip: dict) -> None:
        with self.conn.transaction(), self.conn.cursor() as cur:
            write_clip(cur, clip)


@contextlib.contextmanager
def clip_store(connect):
    """One dev-DB connection (connect() opens it); each save commits on its own (autocommit), like writing a file did."""
    with connect() as conn:
        conn.autocommit = True
        yield DbStore(conn)
