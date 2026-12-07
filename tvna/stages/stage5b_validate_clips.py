#!/usr/bin/env python3
"""Stage 5b helper: check the team's review before stage 5c. Reads the clips from the dev database and changes nothing.
Lists, per place:
- problems: mistakes to fix, e.g. a misspelled status ("verfied"), a district that is not in data/reference/areas.json,
  "nothing" or "" instead of null, a verified place with no district, Maps link or reviewer name;
- to review: places nobody has approved yet, with what is still missing;
- ready: verified places with no problems (stage 5c will give them a place_id).
Exits with 1 when there are problems, so nothing broken goes on to 5c by accident.

Usage:
    python -m tvna.stages.stage5b_validate_clips              # every clip in the database
    python -m tvna.stages.stage5b_validate_clips PP-002 PP-003
"""
import argparse
import difflib
import json
import sys
from pathlib import Path
from typing import List
from urllib.parse import urlsplit

import psycopg

from tvna.db.store import clip_store
from tvna.common import (AREAS_FILE, CATEGORIES, ClipError, as_list, category_list, connect_db, has_maps_code,
                         load_areas, load_clip, match_district)

STATUSES = ["rejected", "needs_review", "auto_added", "verified"]
WAITING = ["needs_review", "auto_added"]
PLACEHOLDERS = {"", "n/a", "na", "none", "nothing", "unknown", "null", "-", "—"}  # should be null
MAPS_HOSTS = {"maps.app.goo.gl", "goo.gl", "google.com", "maps.google.com"}
KEY_FIELDS = 3  # place_name, area, speaker_opinion (completeness)
# Fields the team may type by hand that must hold text (or null). category and area have their own checks.
TEXT_FIELDS = ["place_id", "place_name", "price_range", "area_description", "google_maps_url",
               "opening_hours", "speaker_opinion", "cleaned_by", "cleaner_note", "notes"]
TEXT_LISTS = ["place_name_alt", "menu_items"]  # a list of texts (one text alone is read as a list of one)


def close_to(value: str, choices: List[str]) -> str:
    match = difflib.get_close_matches(value, choices, n=1, cutoff=0.6)
    return f' Did you mean "{match[0]}"?' if match else ""


def show(value) -> str:
    return json.dumps(value, ensure_ascii=False)


def is_maps_link(url: str) -> bool:
    parts = urlsplit(url.strip())
    host = parts.netloc.lower().removeprefix("www.")
    if parts.scheme not in ("http", "https") or host not in MAPS_HOSTS:
        return False
    return host in ("maps.app.goo.gl", "maps.google.com") or parts.path.startswith("/maps")


def placeholder_fields(place: dict) -> List[str]:
    """Fields holding text like "", "N/A" or "nothing" where the team rule says null."""
    found = []
    for key, value in place.items():
        values = value if isinstance(value, list) else [value]
        if any(isinstance(v, str) and v.strip().lower() in PLACEHOLDERS for v in values):
            found.append(key)
    return found


def as_text(value) -> str:
    """How the team should write this value: a number in quotes ("5"); anything else that isn't text -> "…"."""
    if isinstance(value, str):
        return show(value)
    return show(str(value)) if isinstance(value, (int, float)) and not isinstance(value, bool) else '"…"'


def not_text_fields(place: dict) -> List[str]:
    """Fields holding a number, true/false or {...} where text belongs, e.g. price_range 5 instead of "5"."""
    found = [k for k in TEXT_FIELDS if place.get(k) is not None and not isinstance(place[k], str)]
    return found + [k for k in TEXT_LISTS if place.get(k) is not None
                    and not all(isinstance(v, str) for v in as_list(place[k]))]


def check_place(place: dict, areas: List[dict]) -> List[str]:
    """Mistakes in one place record. An empty list means no problems."""
    problems = []
    status = place.get("verification_status")
    if status not in STATUSES:
        hint = close_to(status, STATUSES) if isinstance(status, str) else ""
        problems.append(f"verification_status {show(status)} is not a status (use {', '.join(STATUSES)}).{hint}")

    for key in placeholder_fields(place):
        problems.append(f"{key}: write null, not {show(place[key])}")
    for key in not_text_fields(place):
        value = place[key]
        if key in TEXT_FIELDS and isinstance(value, list) and all(isinstance(v, str) for v in value):
            problems.append(f"{key}: write one text, not a list, e.g. {show('; '.join(value))}")
            continue
        example = (f"[{', '.join(as_text(v) for v in as_list(value))}]" if isinstance(value, list) else as_text(value))
        problems.append(f"{key}: write text in quotes, e.g. {example}, not {show(value)}")

    area = place.get("area")
    if isinstance(area, list):
        districts = [match_district(v, areas) for v in area if isinstance(v, str)]
        example = next((d for d in districts if d), "Prampi Makara")
        problems.append(f'area must be one district as text, e.g. "{example}", not a list '
                        "(one district per place; branches: Capstone 2)")
    elif area is not None and not isinstance(area, str):
        problems.append('area must be one district as text, e.g. "Prampi Makara"')
    names = [a["district"] for a in areas] + [a["district_km"] for a in areas]
    for value in as_list(area):
        if isinstance(value, str) and value.strip().lower() not in PLACEHOLDERS and not match_district(value, areas):
            problems.append(f'area "{value}" is not one of the 14 districts in data/reference/areas.json. '
                            f"Write it exactly as there.{close_to(value, names)}")

    for value in category_list(place.get("category")):
        if value not in CATEGORIES:
            problems.append(f'category "{value}" is not in the category list (field guide, section 9).'
                            f"{close_to(str(value), CATEGORIES)}")

    url = place.get("google_maps_url")
    if isinstance(url, str) and url.strip():
        if not is_maps_link(url):
            problems.append(f"google_maps_url is not a Google Maps link: {url}")
        elif not has_maps_code(url):
            problems.append("google_maps_url has no place code: copy the full link from the browser address bar "
                            "(the long .../maps/place/... link), not the Share button (Google link rule)")

    score, missing = place.get("completeness"), place.get("missing_fields")
    if isinstance(score, (int, float)) and isinstance(missing, list) and len(missing) != KEY_FIELDS - round(score * KEY_FIELDS):
        problems.append(f"missing_fields {missing} doesn't match completeness {score}. Don't edit these two: "
                        "they record what stage 4 found (see data/gemini_answers/)")

    if status == "verified":
        if not place.get("place_name"):
            problems.append("verified, but place_name is empty")
        if not place.get("cleaned_by"):
            problems.append("verified, but cleaned_by is empty: write your name")
        if not as_list(area):
            problems.append("verified, but area is empty. Not found on Google Maps? Keep needs_review (team rule)")
        if not place.get("google_maps_url"):
            problems.append("verified, but google_maps_url is empty. Not found on Google Maps? Keep needs_review")
    elif status in WAITING and place.get("cleaned_by") and not place.get("cleaner_note"):
        problems.append(f"cleaned_by is filled but the status is still {status}. If you are holding it back "
                        "(not found on Google Maps), say why in cleaner_note; if it is checked, write \"verified\"")
    return problems


def fields_to_fill(place: dict) -> list:
    return [f for f in ("area", "google_maps_url") if not place.get(f)]


def still_to_do(place: dict) -> str:
    todo = fields_to_fill(place)
    flags = [f for f in as_list(place.get("flags")) if isinstance(f, str)]
    parts = [f"fill {', '.join(todo)}"] if todo else []
    if flags:
        parts.append(f"check flags: {', '.join(flags)}")
    if place.get("cleaned_by") and place.get("cleaner_note"):
        parts.append(f"held back: {place['cleaner_note']}")
    elif not todo:
        parts.append('district and Maps link filled: check it, then your name in cleaned_by and "verified"')
    return "; ".join(parts)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("clips", nargs="*", help="Clip ids, e.g. PP-002 PP-003 (none = every clip in the database)")
    ap.add_argument("--areas", type=Path, default=AREAS_FILE)
    args = ap.parse_args()
    areas = load_areas(args.areas)

    try:
        with clip_store(connect_db) as store:
            result = check_clips(store, args.clips, areas)
    except psycopg.Error as e:
        sys.exit(f"Database error: {e}\nStopped the run.")
    report(*result)


def check_clips(store, clip_ids: List[str], areas: List[dict]):
    """Check the given clips (every clip when none are given). Returns problems, waiting, ready, rejected, not_yet."""
    problems, waiting, ready = [], [], []
    rejected = not_yet = 0
    clips = []
    for clip_id in clip_ids:
        try:
            clips.append(load_clip(store, clip_id))
        except ClipError as e:
            problems.append((clip_id, [str(e)]))
    for clip in (clips if clip_ids else store.all()):
        name = clip["clip_id"]
        fields = clip.get("fields")
        if fields is None:
            not_yet += 1
            continue
        if not isinstance(fields, list):
            problems.append((name, ["fields must be a list of places"]))
            continue
        for place in fields:
            if not isinstance(place, dict):
                problems.append((name, ["a place in fields is not an object {...}"]))
                continue
            label = f'{name}  "{place.get("place_name")}"'
            found = check_place(place, areas)
            status = place.get("verification_status")
            if found:
                problems.append((label, found))
            elif status == "rejected":
                rejected += 1
            elif status == "verified":
                ready.append(label)
            else:
                waiting.append(f"{label} ({status}): {still_to_do(place)}")
    return problems, waiting, ready, rejected, not_yet


def report(problems, waiting, ready, rejected, not_yet):
    print(f"problems ({len(problems)}):")
    for label, lines in problems:
        print(f"  {label}")
        for line in lines:
            print(f"    - {line}")
    print(f"to review ({len(waiting)}):")
    for line in waiting:
        print(f"  {line}")
    print(f"ready ({len(ready)}): verified, no problems")
    for line in ready:
        print(f"  {line}")
    print(f"rejected ({rejected}), not at stage 4 yet ({not_yet} clip{'' if not_yet == 1 else 's'})")
    if problems:
        sys.exit("Fix the problems above, then run this again. Nothing was changed.")
    print("Next: python -m tvna.stages.stage5c_match_places data/clips/*.json")


if __name__ == "__main__":
    main()
