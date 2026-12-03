#!/usr/bin/env python3
"""Stage 6: build the final dataset for the website, one record per place.
Joins the clip files to the place files (data/places/<place_id>.json) by place_id. Run after stage5c_match_places.py.
Values that can differ between clips (category, price_range, opening_hours,
area_description, menu_items) are kept as lists of unique values. area is one district: the
first one in the place file, else the first one from the clips (one district per branch: Capstone 2). An empty Maps link, opinion or
creator ("", or only spaces) is written as null. Only places the team approved ("verified") are published.
Each place gets one name, place_name from the place file; other names
(aliases, place_name_alt) stay in the pipeline for matching and are not published.
Each place gets its photos (url, source, credit) from its place file; a place with no photo yet, or a mistake in its
photo list, is left out with a warning (stage 5d adds photos). Each mention gets the video link and its cover picture.

Usage:
    python stage6_build_final_dataset.py data/clips/*.json   # -> data/results/final_dataset.json
"""
import argparse
import json
import sys
from pathlib import Path
from typing import Optional

from tvna_common import (
    AREAS_FILE,
    FINAL_DATASET_FILE,
    PLACES_DIR,
    display_path,
    is_rejected,
    is_verified,
    load_areas,
    load_json,
    load_places,
    match_districts,
    norm,
    save_json,
    text_or_none,
)
from tvna_review import photo_problems, photos_of

LIST_FIELDS = ["category", "price_range", "area", "area_description", "opening_hours", "menu_items"]
CHECK_FIELDS = ["category", "price_range", "opening_hours"]


class PublishError(Exception):
    """The dataset can't be built. The message says why; the website file is not changed."""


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
                "See: python stage5d_check_photos.py")
    if not count:
        return (f"{who}: no photo yet, so not published. Add 1 to 5: python stage5d_add_photo.py {place_id} "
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


def build_dataset(clips, places_dir: Path, areas, output) -> dict:
    """The records the website gets. Returns {"result", "warnings", "output", "kept", "no_photo"}; kept=True means
    there was nothing to publish, so the existing website file was left alone. Raises PublishError with a short
    reason when it can't start. Shared by the command and the review page's Publish step."""
    try:
        places = {e["place_id"]: e for e in load_places(places_dir)}
    except ValueError as e:
        raise PublishError(f"Can't read {e}. Fix it (or get it again with git pull). Nothing changed.") from None
    if not places:
        raise PublishError(f"No place files in {display_path(places_dir)}/. Run stage 5c first: "
                           "python stage5c_match_places.py data/clips/*.json")
    records, warnings = {}, []
    no_place_id, no_photo = 0, set()

    def warn(text):
        if text not in warnings:
            warnings.append(text)

    for path in clips:
        clip = load_json(path)
        name = Path(path).name
        clip_id = clip.get("clip_id") or Path(path).stem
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
                warn(f"{label}: {place_id} has no place file, so not published. Run stage 5c (or git pull)")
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
            warnings.append(f"{rec['place_id']}: no place_name in its place file, so the website shows no name")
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

    result = sorted(records.values(), key=lambda r: r["place_id"])
    if no_photo:
        warnings.append(f"{len(no_photo)} verified place{'s' if len(no_photo) > 1 else ''} left out for photos (above)")
    if not result:
        # Never wipe the website file: the wrong folder/glob must not publish [] (stage 6, review page too).
        return {"result": [], "warnings": warnings, "output": output, "kept": True, "no_photo": len(no_photo)}
    save_json(output, result)
    return {"result": result, "warnings": warnings, "output": output, "kept": False, "no_photo": len(no_photo)}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("clips", nargs="+", help="Clip JSON files")
    ap.add_argument("--places-dir", type=Path, default=PLACES_DIR)
    ap.add_argument("--areas", default=AREAS_FILE)
    ap.add_argument("--output", default=FINAL_DATASET_FILE)
    args = ap.parse_args()
    areas = load_areas(args.areas)
    try:
        data = build_dataset(args.clips, args.places_dir, areas, args.output)
    except PublishError as e:
        sys.exit(str(e))
    warnings = data["warnings"]
    if data["kept"]:
        print(f"warnings ({len(warnings)}):")
        for w in warnings:
            print(f"  {w}")
        why = "every verified place still needs a photo" if data["no_photo"] else "no verified places with photos"
        sys.exit(f"Nothing to publish: {why}. {display_path(Path(args.output))} not changed.")
    print(f"{len(data['result'])} places from {len(args.clips)} clips -> {args.output}")
    print(f"warnings ({len(warnings)}):")
    for w in warnings:
        print(f"  {w}")


if __name__ == "__main__":
    main()
