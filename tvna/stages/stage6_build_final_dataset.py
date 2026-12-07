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
The records are written to tvna.final_dataset in the dev database in one transaction and to the JSON file.
In the table a place with no row yet is added from the clips; a place that already has a row keeps its 8 team-owned
fields (place_name, category, price_range, area, area_description, google_maps_url, opening_hours, menu_items) and
only its popularity, photos and mentions are refreshed, so team edits via the Compare box are not overwritten.
A place no longer published is deleted. published_at moves only for rows written, so a second run changes nothing.
With clip ids the build is partial, so only the JSON file is written and the table is left alone.

Usage:
    python -m tvna.stages.stage6_build_final_dataset                   # every clip -> tvna.final_dataset + data/results/final_dataset.json
    python -m tvna.stages.stage6_build_final_dataset PP-<id> PP-<id>   # only those clips -> data/results/final_dataset.json
"""
import argparse
import json
import sys
from pathlib import Path
from typing import List, Optional

import psycopg

from tvna.db.store import FinalDatasetStore, PlaceStore, clip_store
from tvna.common import (
    AREAS_FILE,
    FINAL_DATASET_FILE,
    ClipError,
    connect_db,
    display_path,
    is_rejected,
    is_verified,
    load_areas,
    load_clip,
    match_districts,
    norm,
    save_json,
    text_or_none,
)
from tvna.review import photo_problems, photos_of

LIST_FIELDS = ["category", "price_range", "area", "area_description", "opening_hours", "menu_items"]
CHECK_FIELDS = ["category", "price_range", "opening_hours"]


def add_unique(values, new) -> list:
    """Add each value not there yet (capitals and spaces ignored). A number typed by hand is added as text
    ("5"), so it is neither lost nor joined with another number. Returns the values that were not text."""
    not_text = []
    for v in new if isinstance(new, list) else [new]:
        if v is not None and not isinstance(v, str):
            not_text.append(v)
            if not isinstance(v, (int, float)) or isinstance(v, bool):
                continue  # true/false, {...}: nothing sensible to show
            v = str(v)
        if v and norm(v) not in {norm(x) for x in values}:
            values.append(v)
    return not_text


def photo_warning(place) -> Optional[str]:
    """Why this place can't be published for its photos, or None when it has 1 to 5 good ones."""
    place_id, name = place["place_id"], text_or_none(place.get("place_name"))
    who = f'{place_id} "{name}"' if name else f"{place_id} (no name)"
    count, problems = photo_problems(place)
    if problems:
        return (f"{who}: {len(problems)} photo problem{'s' if len(problems) > 1 else ''}, so not published. "
                "See: python -m tvna.stages.stage5d_check_photos")
    if not count:
        return (f"{who}: no photo yet, so not published. Add 1 to 5: python -m tvna.stages.stage5d_add_photo {place_id} "
                '<photo file or image link> --source "Google Maps" --credit "<who>"')
    return None


def https_link(value, label: str, warn) -> Optional[str]:
    """A link for the website: https only (the page puts it in a link or a picture); anything else -> null, warned."""
    link = text_or_none(value)
    if link and not link.startswith("https://"):
        warn(f"{label} {json.dumps(link, ensure_ascii=False)} is not an https:// link, published as null")
        return None
    return link


def new_record(place):
    rec = {
        "place_id": place["place_id"],
        "place_name": text_or_none(place.get("place_name")),
        "category": [],
        "price_range": [],
        "area": [],
        "area_description": [],
        "google_maps_url": text_or_none(place.get("google_maps_url")),
        "photos": [{"url": photo["url"], "source": text_or_none(photo["source"]), "credit": text_or_none(photo["credit"])}
                   for photo in photos_of(place)],
        "opening_hours": [],
        "menu_items": [],
        "popularity": 0,
        "mentions": [],
    }
    add_unique(rec["area"], place.get("area"))
    return rec


def read_clips(store, clip_ids: List[str]) -> List[dict]:
    """The clips to build from: the given ids, or every clip that is not a duplicate. A bad id stops the run."""
    if not clip_ids:
        return [c for c in store.all() if not c.get("duplicate_of")]
    try:
        return [load_clip(store, clip_id) for clip_id in clip_ids]
    except ClipError as e:
        sys.exit(f"{e} Nothing changed.")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("clips", nargs="*", help="Clip ids, e.g. PP-002 PP-003 (none = every clip in the database)")
    ap.add_argument("--areas", default=AREAS_FILE)
    ap.add_argument("--output", default=FINAL_DATASET_FILE)
    args = ap.parse_args()

    areas = load_areas(args.areas)
    try:
        with clip_store(connect_db) as store:
            clips = read_clips(store, args.clips)
            places = {e["place_id"]: e for e in PlaceStore(store.conn).all()}
            if not places:
                sys.exit("No places in the database. Run stage 5c first: python -m tvna.stages.stage5c_match_places")
            build(clips, places, areas, args.output, None if args.clips else FinalDatasetStore(store.conn))
    except psycopg.Error as e:
        sys.exit(f"Database error: {e}\nStopped the run.")


def build_records(clips, places, areas):
    """Join the clips to the places: (records, warnings, no_photo). Writes nothing, so the review page can show
    what stage 6 would publish. `records` is sorted by place_id; `no_photo` holds the place_ids left out for photos."""
    records, warnings = {}, []
    no_place_id, no_photo = 0, set()

    def warn(text):
        if text not in warnings:
            warnings.append(text)

    for clip in clips:
        clip_id = name = clip["clip_id"]
        source = clip.get("source") or {}
        creator = text_or_none(source.get("creator"))
        published = False

        for f in clip.get("fields") or []:
            place_id = f.get("place_id")
            label = f'{name} "{f.get("place_name")}"'
            if is_rejected(f):
                continue
            if not place_id:
                no_place_id += 1
                continue
            if not is_verified(f):
                status = json.dumps(f.get("verification_status"), ensure_ascii=False)
                warn(f"{label}: verification_status {status}, not verified by the team, left out")
                continue
            if place_id not in places:
                warn(f"{label}: {place_id} has no place in the database, so not published. Run stage 5c")
                continue
            photo_reason = photo_warning(places[place_id])
            if photo_reason:
                warn(photo_reason)
                no_photo.add(place_id)
                continue
            if place_id not in records:
                records[place_id] = new_record(places[place_id])
            rec = records[place_id]
            published = True

            for key in LIST_FIELDS:
                for value in add_unique(rec[key], f.get(key)):
                    number = isinstance(value, (int, float)) and not isinstance(value, bool)
                    if key == "area" and number:
                        continue  # kept as text ("7"), so the district check below warns about it
                    warn(f"{label}: {key} {json.dumps(value, ensure_ascii=False)} is not text, "
                         + ("left out" if key == "area" or not number else f'published as "{value}"')
                         + ". Fix the clip (stage 5b lists it)")

            opinion = text_or_none(f.get("speaker_opinion"))
            mention = next((m for m in rec["mentions"] if m["clip_id"] == clip_id), None)
            if mention:
                # Same place named twice in one clip: one mention, different opinions joined.
                old = mention["speaker_opinion"]
                if opinion and norm(opinion) not in {norm(o) for o in (old or "").split("; ")}:
                    mention["speaker_opinion"] = f"{old}; {opinion}" if old else opinion
            else:
                rec["mentions"].append({"clip_id": clip_id, "creator": creator,
                                        "video_url": https_link(source.get("url"), f"{name}: source.url", warn),
                                        "cover_url": https_link(source.get("cover_url"), f"{name}: source.cover_url",
                                                                warn),
                                        "speaker_opinion": opinion})

        if published and not creator:
            warn(f"{name}: no creator, so this clip is not counted in popularity")

    if no_place_id:
        warn(f"{no_place_id} place{'s have' if no_place_id > 1 else ' has'} no place_id yet, so not published. "
             "Stage 5c lists them (waiting for review, or unclear)")
    for rec in records.values():
        if not rec["place_name"]:
            warnings.append(f"{rec['place_id']}: no place_name, so the website shows no name")
        rec["popularity"] = len({norm(m["creator"]) for m in rec["mentions"] if m["creator"]})
        districts, not_districts = match_districts(rec["area"], areas)
        for value in not_districts:
            warnings.append(f"{rec['place_id']}: area {value!r} is not a district in areas.json, left out")
        rec["area"] = districts[0] if districts else None
        if len(districts) > 1:
            warnings.append(f"{rec['place_id']}: more than one district {districts}, the website shows "
                            f"{districts[0]!r} (one district per branch: Capstone 2)")
        for key in CHECK_FIELDS:
            if len(rec[key]) > 1:
                warnings.append(f"{rec['place_id']}: clips disagree on {key}: {rec[key]}")

    return sorted(records.values(), key=lambda r: r["place_id"]), warnings, no_photo


def build(clips, places, areas, output, final_store=None):
    result, warnings, no_photo = build_records(clips, places, areas)
    if no_photo:
        warnings.append(f"{len(no_photo)} verified place{'s' if len(no_photo) > 1 else ''} left out for photos (above)")
    if not result and no_photo:
        print(f"warnings ({len(warnings)}):")
        for w in warnings:
            print(f"  {w}")
        sys.exit(f"Nothing to publish: every verified place still needs a photo. {display_path(Path(output))} "
                 "not changed.")
    counts = final_store.replace(result) if final_store else None
    save_json(output, result)

    print(f"{len(result)} places from {len(clips)} clips -> {output}")
    print("database: " + (", ".join(f"{n} {k}" for k, n in counts.items()) if counts
                          else "not written (clip ids given, so only the file)"))
    print(f"warnings ({len(warnings)}):")
    for w in warnings:
        print(f"  {w}")


if __name__ == "__main__":
    main()
