#!/usr/bin/env python3
"""Stage 5c: give each place in the clips a place_id, from the places in the dev database.
Run after the team review (stage 5b). Only places the team approved ("verification_status": "verified") are
matched. Rejected places are skipped; all others are listed as waiting for review and nothing is changed for them,
so a name Gemini got wrong can't become a place's name on the website. Each approved place is checked in this order:
1. same Google Maps link -> matched
2. same name or alias (ignoring capitals, spaces and punctuation) -> matched
3. name score 95 or more (Latin names only) -> matched; the new spelling is saved as an alias
4. score 75-94, one name inside the other, or a close Khmer name -> unclear: place_id stays null
5. anything else -> a new place with a fresh id (tvna_p_ + a uuid hex).
For an unclear place, the team writes the suggested place_id in the clip (same place) or "new" (a different
place), then runs this again. Every name that gets a place_id is saved as an alias, so it matches exactly next time.
Each place keeps one district (area, text). A clip that names another district is reported; the first one stays
(one district per branch: Capstone 2).
Places and clips are saved in one transaction (places first), so a clip never points to a missing place.

Usage:
    python -m tvna.stages.stage5c_match_places PP-<id> PP-<id>      (no ids = every clip in the database)
"""
import argparse
import sys
from typing import List

import psycopg

from tvna.db.store import PlaceStore, clip_store
from tvna.common import AREAS_FILE, ClipError, connect_db, load_areas, load_clip
from tvna.matching import MatchError, NEW, match_clips


def print_report(result: dict) -> None:
    """Print a match_clips result exactly as the command always has."""
    report = result["report"]
    for group, entries in report.items():
        print(f"{group} ({len(entries)}):")
        for entry in entries:
            print(f"  {entry['text']}")
    print(f"skipped ({result['skipped']}): already have a place_id, rejected, or no name")
    if result["maps_problems"]:
        print(f"Maps link problems ({len(result['maps_problems'])}):")
        for line in result["maps_problems"]:
            print(f"  {line}")
    if report["waiting for review"]:
        print('Waiting places are matched (and published by stage 6) once the team checks them (5b) and writes '
              '"verification_status": "verified". Then run this again.')
    if report["unclear"]:
        print(f'For each unclear place: write the place_id in the clip if it is the same place, or "{NEW}" if not. '
              "Then run this again.")
    print("Next: python -m tvna.stages.stage6_build_final_dataset")


def read_clips(store, clip_ids: List[str]) -> List[dict]:
    """The clips to match, read without the transcript and links (matching only changes place_ids): the given ids, or
    every clip. A bad id stops the run before anything is matched."""
    if not clip_ids:
        return store.all_for_edit()
    try:
        return [load_clip(store, clip_id, "get_for_edit") for clip_id in clip_ids]
    except ClipError as e:
        raise MatchError(f"{e} Nothing changed.")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("clips", nargs="*", help="Clip ids, e.g. PP-002 PP-003 (none = every clip in the database)")
    ap.add_argument("--areas", default=AREAS_FILE)
    args = ap.parse_args()

    areas = load_areas(args.areas)
    try:
        with clip_store(connect_db) as store:
            result = match_clips(read_clips(store, args.clips), PlaceStore(store.conn), areas, apply=True)
    except MatchError as e:
        sys.exit(str(e))
    except psycopg.Error as e:
        sys.exit(f"Database error: {e}\nStopped the run.")
    print_report(result)


if __name__ == "__main__":
    main()
