#!/usr/bin/env python3
"""Stage 6: build the final dataset for the website, one record per place.
Joins the clips to the places in the dev database by place_id. Run after stage5c_match_places.py (and 5d for photos).
Clips marked duplicate_of are left out.
Values that can differ between clips (category, price_range, opening_hours,
area_description, menu_items) are kept as lists of unique values. area is one district: the
first one of the place, else the first one from the clips (one district per branch: Capstone 2). An empty Maps link, opinion or
creator ("", or only spaces) is written as null. Only places the team approved ("verified") are published.
Each place gets one name, place_name from the place; other names
(aliases, place_name_alt) stay in the pipeline for matching and are not published.
Each place gets its photos (url, source, credit) from the place; a place with no photo yet, or a mistake in its
photo list, is left out with a warning (stage 5d adds photos). Each mention gets the video link and its cover picture.
The records are written to tvna.final_dataset in the dev database in one transaction. No file is written.
In the table a place with no row yet is added from the clips; a place that already has a row keeps its 8 team-owned
fields (place_name, category, price_range, area, area_description, google_maps_url, opening_hours, menu_items) and
only its popularity, photos and mentions are refreshed, so team edits via the Compare box are not overwritten.
A place no longer published is deleted. published_at moves only for rows written, so a second run changes nothing.
With clip ids only the places of those clips are written, and only those clips are added as new mentions (a clip
not named is not published); the mentions already in a row stay. Nothing is ever deleted then.

Usage:
    python -m tvna.stages.stage6_build_final_dataset                   # every clip -> tvna.final_dataset (also removes)
    python -m tvna.stages.stage6_build_final_dataset PP-<id> PP-<id>   # publish only these clips, delete nothing
"""
import argparse
import sys
from typing import List

import psycopg

from tvna.db.store import FinalDatasetStore, PlaceStore, clip_store
from tvna.common import AREAS_FILE, ClipError, connect_db, load_areas, load_clip
from tvna.dataset import build_records


def touched_places(clips) -> set:
    return {f["place_id"] for c in clips for f in c.get("fields") or [] if f.get("place_id")}


def read_clips(store, clip_ids: List[str], final_store) -> List[dict]:
    """The clips to build from: every clip that is not a duplicate, or the given ids plus the clips already published
    on the same places (so a row keeps its old mentions and popularity). A bad id stops the run."""
    if not clip_ids:
        return [c for c in store.all_for_build() if not c.get("duplicate_of")]
    try:
        chosen = [load_clip(store, clip_id, "get_for_build") for clip_id in clip_ids]
    except ClipError as e:
        sys.exit(f"{e} Nothing changed.")
    given, touched = {c["clip_id"] for c in chosen}, touched_places(chosen)
    on_site = {clip_id for place_id, clip_id in final_store.published_mentions() if place_id in touched}
    older = [c for c in store.all_for_build() if c["clip_id"] in on_site - given and not c.get("duplicate_of")]
    return sorted(chosen + older, key=lambda c: c["clip_id"])   # same order as a full run, so mentions do not reorder


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("clips", nargs="*", help="Clip ids, e.g. PP-002 PP-003 (none = every clip in the database)")
    ap.add_argument("--areas", default=AREAS_FILE)
    args = ap.parse_args()

    areas = load_areas(args.areas)
    try:
        with clip_store(connect_db) as store:
            final_store = FinalDatasetStore(store.conn)
            clips = read_clips(store, args.clips, final_store)
            places = {e["place_id"]: e for e in PlaceStore(store.conn).all()}
            if not places:
                sys.exit("No places in the database. Run stage 5c first: python -m tvna.stages.stage5c_match_places")
            only = touched_places([c for c in clips if c["clip_id"] in args.clips]) if args.clips else None
            build(clips, places, areas, final_store, only)
    except psycopg.Error as e:
        sys.exit(f"Database error: {e}\nStopped the run.")


def build(clips, places, areas, final_store=None, only=None):
    """`only` = the place_ids to write (clip ids were given): other places and old rows are left alone."""
    result, warnings, no_photo = build_records(clips, places, areas)
    if only is not None:
        result = [r for r in result if r["place_id"] in only]
    if no_photo:
        warnings.append(f"{len(no_photo)} verified place{'s' if len(no_photo) > 1 else ''} left out for photos (above)")
    if not result and no_photo:
        print(f"warnings ({len(warnings)}):")
        for w in warnings:
            print(f"  {w}")
        sys.exit("Nothing to publish: every verified place still needs a photo. Database not changed.")
    counts = final_store.replace(result, prune=only is None) if final_store else None

    print(f"{len(result)} places from {len(clips)} clips")
    print("database: " + (", ".join(f"{n} {k}" for k, n in counts.items()) if counts
                          else "not written"))
    print(f"warnings ({len(warnings)}):")
    for w in warnings:
        print(f"  {w}")


if __name__ == "__main__":
    main()
