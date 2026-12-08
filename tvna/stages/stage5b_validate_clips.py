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
import sys
from pathlib import Path
from typing import List

import psycopg

from tvna.db.store import clip_store
from tvna.common import AREAS_FILE, ClipError, as_list, connect_db, load_areas, load_clip
from tvna.checks import check_place, fields_to_fill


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
    print("Next: python -m tvna.stages.stage5c_match_places")


if __name__ == "__main__":
    main()
