#!/usr/bin/env python3
"""Step R: the review page's local server. Serves the page in review/ and a small JSON API, so the team can do
5b, 5c and 5d in a browser instead of editing JSON. Only on this computer (127.0.0.1); saves go through tvna_review,
with the same checks as stage5b_validate_clips.py and stage5d_add_photo.py. Clips and places live in the dev database. Every message is in tvna/web/static/texts_en.json.

API:
    GET  /api/clips                              every clip: id, caption start, its places with group, photo count,
                                                 published (this clip), place_published (the place has a row), problem count
    GET  /api/clips/PP-002                       one clip, its version, and each place's problems and what is left to fill
    GET  /api/clips/PP-002/preview               the records stage 6 would publish for this clip (read-only)
    POST /api/clips/PP-002/places/1              {"version": "...", "changes": {...}} -> the saved place
                                                 (also updates the place record for name, Maps link and district)
    POST /api/clips/PP-002/places/1/place-id     {"version": "...", "place_id": "tvna_p_0001" | "new"}
    POST /api/clips/PP-002/places/1/new-place    {"version": "..."} -> a new place + its id, written into the clip
    POST /api/match                              {"clip_ids": ["PP-002", ...] | null, "apply": bool} -> match report
                                                 (null or [] = every clip)
    POST /api/publish                            {"clips": ["PP-002", ...]} publish only those clips (stage 6) -> {ok, output, error}
    GET  /api/places/tvna_p_0001/photos          place photos, problems and count
    POST /api/places/tvna_p_0001/photos          {"url" | "data", "source", "credit"} -> new photo entry
    POST /api/places/tvna_p_0001/photos/1/remove remove photo 1
    POST /api/places/tvna_p_0001/photos/2/move   {"to": 1} -> reordered photos
    GET  /api/places?q=name&maps=link            places that may be the same place, each with its photo count
    GET  /api/places/tvna_p_0001/compare?clip=PP-002&n=1
                                                 a published place's row (8 team fields + popularity/photos/mentions)
                                                 beside what this clip's matched field says, and the new values
    POST /api/places/tvna_p_0001/compare         {"published_at": "...", "fields": {...}} -> save the 8 team fields
                                                 of the published row (version-guarded; 409 if it changed meanwhile)
    GET  /api/texts                              tvna/web/static/texts_en.json
    GET  /api/choices                            districts, categories, statuses, reviewers

Usage:
    python -m tvna.web.app [--port 8765] [--areas data/reference/areas.json]
"""
import argparse
import base64
import binascii
import json
import re
import subprocess
import sys
import tempfile
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, unquote, urlsplit

import psycopg

import tvna.photos as tvna_photos
import tvna.review as tr
from tvna import dataset, matching
from tvna.checks import check_place, fields_to_fill, is_maps_link
from tvna.db.store import FINAL_LIST_COLUMNS, FINAL_TEAM_SCALARS, FinalDatasetStore, clip_store, place_store
from tvna.transcript import split_transcript
from tvna.common import (AREAS_FILE, BASE_DIR, CATEGORIES, CLIP_ID, PLACE_ID, as_list, connect_db,
                         has_maps_code, is_verified, load_areas, load_json, maps_key, match_district, name_key,
                         name_score, norm, text_or_none)

HOST = "127.0.0.1"
DEFAULT_PORT = 8765
STATIC_DIR = Path(__file__).resolve().parent / "static"
STATIC_TYPES = {".html": "text/html; charset=utf-8", ".js": "text/javascript; charset=utf-8",
                ".css": "text/css; charset=utf-8", ".json": "application/json; charset=utf-8",
                ".svg": "image/svg+xml", ".woff2": "font/woff2"}
MAX_BODY = 64 * 1024
MAX_PHOTO_BODY = 30 * 1024 * 1024  # up to 20 MB raw photo in base64
CAPTION_CHARS = 100
SEARCH_LIMIT = 10
CACHE_SECONDS = 30  # how long the page keeps the places and published rows before asking the database again
SEARCH_SCORE = 70  # lower than 5c's "unclear" (75): this box is for a person to look, not to decide
CONTAINED_MIN = 3
SECURITY_HEADERS = {
    "Cache-Control": "no-store",
    "X-Content-Type-Options": "nosniff",
    "X-Frame-Options": "DENY",
    "Content-Security-Policy": "default-src 'self'; img-src 'self' https: data: blob:; frame-ancestors 'none'",
}


class ApiError(Exception):
    def __init__(self, status: int, key: str, **values):
        super().__init__(tr.text(key, **values))
        self.status = status


def place_status(place, areas) -> dict:
    """The place's group (as in stage5b_validate_clips.py), its problems and, while waiting, what is left to do."""
    if not isinstance(place, dict):
        return {"group": "problems", "problems": [tr.text("api.not_a_place")], "to_fill": None, "held_back": None}
    problems = check_place(place, areas)
    status = place.get("verification_status")
    if problems:
        group = "problems"
    elif status == "rejected":
        group = "rejected"
    elif status == "verified":
        group = "ready"
    else:
        group = "to_review"
    waiting = group == "to_review"
    held_back = place.get("cleaner_note") if place.get("cleaned_by") else None
    return {"group": group, "problems": problems, "to_fill": fields_to_fill(place) if waiting else None,
            "held_back": held_back if waiting else None}


def caption_start(clip: dict):
    source = clip.get("source")
    caption = text_or_none(source.get("caption")) if isinstance(source, dict) else None
    return caption[:CAPTION_CHARS] if caption else None


def real_place_id(value):
    """A place_id only if it is a real id (tvna_p_XXXX), not "new", null, or anything else."""
    return value if isinstance(value, str) and PLACE_ID.fullmatch(value) else None


def published_mentions(server) -> set:
    """(place_id, clip_id) pairs already in tvna.final_dataset: a clip's place is published when this clip's mention is
    in the place's row (a new clip on an already-published place still waits for its Publish)."""
    return server.cached("published", server.final.published_mentions)


def photo_counts(server) -> dict:
    """place_id -> photo count, for the places in the database (count None when a place's photos are unreadable)."""
    counts = {}
    for place in server.cached("places", server.places.all):
        place_id = place.get("place_id")
        if isinstance(place_id, str):
            counts[place_id] = tr.photo_problems(place)[0]
    return counts


def clip_summary(clip: dict, areas, published, counts) -> dict:
    rows = {place_id for place_id, _ in published}   # places that have a published row (any clip)
    fields = clip.get("fields")
    places = None
    if isinstance(fields, list):
        places = []
        for number, place in enumerate(fields, 1):
            info = place_status(place, areas)
            place = place if isinstance(place, dict) else {}
            real = real_place_id(place.get("place_id"))
            places.append({"number": number, "place_name": place.get("place_name"),
                           "verification_status": place.get("verification_status"),
                           "place_id": place.get("place_id"),
                           "photo_count": counts.get(real) if real else None,
                           "published": bool(real) and (real, clip["clip_id"]) in published,
                           "place_published": bool(real) and real in rows,
                           "group": info["group"], "problems": len(info["problems"])})
    return {"clip_id": clip["clip_id"], "caption": caption_start(clip), "places": places}


def list_clips(server, body) -> dict:
    clips = [c for c in server.clips.all_small() if CLIP_ID.fullmatch(c["clip_id"]) and not c.get("duplicate_of")]
    published, counts = published_mentions(server), photo_counts(server)
    return {"clips": [clip_summary(c, server.areas, published, counts) for c in clips]}


def clip_of(server, clip_id: str, for_save: bool = False) -> dict:
    """The clip from the database, without stt_settings, ground_truth and the cover link (for_save: only its places,
    enough to save them). Never save it whole. A bad id or a missing clip is a 404; a clip stage 4 has not run on is
    a 422."""
    if not CLIP_ID.fullmatch(clip_id):
        raise ApiError(404, "api.bad_id")
    clip = server.clips.get_for_edit(clip_id) if for_save else server.clips.get_for_view(clip_id)
    if clip is None or clip.get("duplicate_of"):
        raise ApiError(404, "api.no_clip_db", clip_id=clip_id)
    if not isinstance(clip.get("fields"), list):
        raise ApiError(422, "api.as_is", message=tr.text("review.no_fields", file=clip_id))
    return clip


def current_clip(server, clip_id: str, version, for_save: bool = False) -> dict:
    """The clip as it is now; 409 when it is not the version the person opened. Call inside tr.clip_lock(clip_id)."""
    clip = clip_of(server, clip_id, for_save)
    if tr.clip_version(clip) != version:
        raise ApiError(409, "api.as_is", message=tr.text("review.changed_db", clip_id=clip_id))
    return clip


def read_one(server, body, clip_id: str) -> dict:
    clip = clip_of(server, clip_id)
    places = [{"number": n, **place_status(p, server.areas)} for n, p in enumerate(clip["fields"], 1)]
    return {"clip": clip, "version": tr.clip_version(clip), "places": places, "segments": segments(clip)}


def preview_clip(server, body, clip_id: str) -> dict:
    """GET /api/clips/PP-002/preview: what stage 6 would put on the website for this clip's places, read-only.
    Builds from every non-duplicate clip and every place, so a place named in several clips has the right mentions.
    Each record carries `numbers` (the clip's place numbers), so the page can send one back to Clean."""
    clip = clip_of(server, clip_id)
    # A clip file the page can still read may hold a field that is not {...}; stage 6 never sees those, so skip them.
    clips = [{**c, "fields": [f for f in (c.get("fields") or []) if isinstance(f, dict)]}
             for c in server.clips.all_for_build() if not c.get("duplicate_of")]
    places = {e["place_id"]: e for e in server.cached("places", server.places.all)}
    records, warnings, _ = dataset.build_records(clips, places, server.areas)
    numbers = {}
    for number, place in enumerate(clip["fields"], 1):
        place_id = real_place_id(place.get("place_id")) if isinstance(place, dict) else None
        if place_id:
            numbers.setdefault(place_id, []).append(number)
    preview = [{"numbers": numbers[r["place_id"]], **r} for r in records if r["place_id"] in numbers]
    return {"clip_id": clip_id, "places": preview,
            "warnings": [w for w in warnings
                         if any(re.search(rf"\b{re.escape(place_id)}\b", w) for place_id in numbers)]}


def segments(clip: dict) -> list:
    """The transcript in the numbered sentences stage 4 gave Gemini, so segment_ids can be shown."""
    stt = clip.get("stt")
    transcript = text_or_none(stt.get("transcript")) if isinstance(stt, dict) else None
    return split_transcript(transcript) if transcript else []


def save_one(server, body, clip_id: str, number: str) -> dict:
    if not CLIP_ID.fullmatch(clip_id):
        raise ApiError(404, "api.bad_id")
    try:
        request = json.loads(body)
    except ValueError:
        raise ApiError(400, "api.bad_json") from None
    if not isinstance(request, dict) or not isinstance(request.get("version"), str) or "changes" not in request:
        raise ApiError(400, "api.bad_body")
    with tr.clip_lock(clip_id):
        clip = current_clip(server, clip_id, request["version"], for_save=True)
        try:
            result = tr.save_review(server.clips, clip, int(number), request["changes"], server.areas)
        except tr.ReviewError as e:
            raise ApiError(400, "api.as_is", message=str(e)) from None
        place, place_id = result["place"], real_place_id(result["place"].get("place_id"))
        if result["saved"] and place_id and is_verified(place):
            tr.sync_place(server, place_id, place)   # an edit of a published place also updates the place record
    info = place_status(result["place"], server.areas)
    return {**result, "group": info["group"], "to_fill": info["to_fill"], "held_back": info["held_back"]}


def texts(server, body) -> dict:
    return load_json(tr.TEXTS_FILE)


def choices(server, body) -> dict:
    return {"areas": server.areas, "categories": CATEGORIES, "statuses": tr.PERSON_STATUSES,
            "reviewers": tr.REVIEWERS}


def names_of(place: dict) -> list:
    return [n for n in [place.get("place_name"), *as_list(place.get("aliases"))] if isinstance(n, str)]


def contained(a: str, b: str) -> bool:
    return min(len(a), len(b)) >= CONTAINED_MIN and (a in b or b in a)


def maps_code(url) -> str | None:
    """The stable place code in a full Maps link (the same for every link to one place), read with no internet.
    None when the link carries no code in its text: a short Share link is not followed (the Google link rule asks
    the team to paste the full address-bar link, so a verified place always has one)."""
    url = text_or_none(url)
    if not url or not has_maps_code(url):
        return None
    try:
        return maps_key(url)
    except ValueError:
        return None


def likeness(place: dict, names: list, link, link_code) -> dict:
    """How much a place file looks like the place being reviewed: the same Maps link (its place code, so two
    different full links for one place still match, with no internet), or names alike as in stage 5c (score, or
    one name inside the other)."""
    place_link = text_or_none(place.get("google_maps_url"))
    if link and place_link == link:
        return {"why": "link", "score": 100}
    if link_code and maps_code(place_link) == link_code:
        return {"why": "link", "score": 100}
    pairs = [(a, b) for a in names for b in names_of(place)]
    score = max((name_score(a, b) for a, b in pairs), default=0)
    if score >= SEARCH_SCORE or any(contained(name_key(a), name_key(b)) for a, b in pairs):
        return {"why": "name", "score": score}
    return {"why": None, "score": score}


def find_places(server, query) -> dict:
    asked = parse_qs(query.decode(), keep_blank_values=True)
    names = [n for n in filter(None, map(text_or_none, asked.get("q", []))) if name_key(n)]
    link = text_or_none((asked.get("maps") or [None])[0])
    link_code = maps_code(link)
    found = []
    for place in server.cached("places", server.places.all):
        alike = likeness(place, names, link, link_code)
        if alike["why"]:
            count, _ = tr.photo_problems(place)
            found.append({"place_id": place["place_id"], "place_name": place.get("place_name"),
                          "aliases": names_of(place)[1:], "area": place.get("area"),
                          "google_maps_url": place.get("google_maps_url"), "photos": count, **alike})
    found.sort(key=lambda f: (f["why"] != "link", -f["score"], f["place_id"]))
    return {"places": found[:SEARCH_LIMIT]}


# --- Match (stage 5c): give verified places a place_id ---

MATCH_LOCK = threading.Lock()  # one match at a time (5c numbers new places; two at once would clash)
GROUP_KEYS = {"matched": "matched", "new": "new", "unclear": "unclear", "unknown_id": "unknown_id",
              "waiting for review": "waiting"}


def suggestion(place_id: str, by_id: dict) -> dict:
    """A suggested existing place, for an unclear place's \"same place?\" card on the page."""
    place = by_id.get(place_id)
    if not isinstance(place, dict):
        return {"place_id": place_id, "place_name": None, "aliases": [], "area": None,
                "google_maps_url": None, "photos": None}
    count, _ = tr.photo_problems(place)
    return {"place_id": place_id, "place_name": place.get("place_name"), "aliases": names_of(place)[1:],
            "area": place.get("area"), "google_maps_url": place.get("google_maps_url"), "photos": count}


def match_response(result: dict) -> dict:
    """Turn a stage5c.match_clips result into the page's JSON (clean group keys; unclear places carry suggestions)."""
    by_id = result["by_id"]
    groups = {}
    for group, key in GROUP_KEYS.items():
        entries = []
        for e in result["report"][group]:
            item = {"clip_id": e["clip_id"], "number": e["number"], "place_name": e["place_name"],
                    "place_id": e["place_id"], "text": e["text"]}
            if group == "unclear":
                item["suggestions"] = [suggestion(pid, by_id) for pid in e["suggestions"]]
            entries.append(item)
        groups[key] = entries
    return {"applied": result["applied"],
            "maps_problems": result["maps_problems"], "skipped": result["skipped"], "groups": groups}


def match_clip_list(server, request) -> list:
    """The clips to match: the ids asked for, or (null or []) every clip that is not a duplicate. A bad id or a clip
    that is not there is a 400 before anything changes; a duplicate_of clip is skipped."""
    ids = request.get("clip_ids")
    if not ids:
        if ids not in (None, []):
            raise ApiError(400, "api.bad_clip_ids")
        return [c for c in server.clips.all_for_edit() if not c.get("duplicate_of")]
    if not isinstance(ids, list) or not all(isinstance(i, str) and CLIP_ID.fullmatch(i) for i in ids):
        raise ApiError(400, "api.bad_clip_ids")
    clips = []
    for clip_id in dict.fromkeys(ids):
        clip = server.clips.get_for_edit(clip_id)
        if clip is None:
            raise ApiError(400, "api.bad_clip_ids")
        if not clip.get("duplicate_of"):
            clips.append(clip)
    return clips


def run_match(server, body) -> dict:
    """POST /api/match {\"clip_ids\", \"apply\"}: run stage 5c on those clips (null or [] = every clip). apply=false
    previews (saves nothing); apply=true saves, like the command."""
    try:
        request = json.loads(body or b"{}")
    except ValueError:
        raise ApiError(400, "api.bad_json") from None
    if not isinstance(request, dict):
        raise ApiError(400, "api.bad_match")
    apply = request.get("apply") is True
    if not MATCH_LOCK.acquire(blocking=False):
        raise ApiError(409, "api.match_busy")
    try:
        clips = match_clip_list(server, request)
        try:
            result = matching.match_clips(clips, server.places, server.areas, apply=apply)
        except matching.MatchError as e:
            raise ApiError(422, "api.as_is", message=str(e)) from None
        return match_response(result)
    finally:
        MATCH_LOCK.release()


PUBLISH_LOCK = threading.Lock()  # one build at a time (stage 6 writes the whole dataset)
STAGE6 = "tvna.stages.stage6_build_final_dataset"


def run_publish(server, body) -> dict:
    """POST /api/publish {"clips": ["PP-002", ...]}: publish only those clips into tvna.final_dataset (stage 6 with
    clip ids): their places are added or refreshed, no other clip is published, nothing is deleted. Safe to run twice;
    a place with no photo is left out (its clip stays on the list). Returns the build's output."""
    try:
        request = json.loads(body or b"{}")
    except ValueError:
        raise ApiError(400, "api.bad_json") from None
    clips = request.get("clips") if isinstance(request, dict) else None
    if not isinstance(clips, list) or not clips or not all(isinstance(c, str) for c in clips):
        raise ApiError(400, "api.bad_publish_body")
    for clip_id in clips:
        clip_of(server, clip_id)
    if not PUBLISH_LOCK.acquire(blocking=False):
        raise ApiError(409, "api.publish_busy")
    try:
        proc = subprocess.run(
            [sys.executable, "-m", STAGE6, *clips, "--areas", str(server.areas_file)],
            capture_output=True, text=True, timeout=180, cwd=str(BASE_DIR))
        return {"ok": proc.returncode == 0, "output": proc.stdout.strip(),
                "error": proc.stderr.strip() or None}
    except subprocess.TimeoutExpired:
        raise ApiError(504, "api.publish_slow") from None
    finally:
        PUBLISH_LOCK.release()


def set_place_id(server, body, clip_id: str, number: str) -> dict:
    """POST /api/clips/PP-002/places/1/place-id {\"version\", \"place_id\"}: write the team's choice for an unclear or
    new place into the clip (an existing place_id, or \"new\"). Then the next match reads it, like the command's flow."""
    if not CLIP_ID.fullmatch(clip_id):
        raise ApiError(404, "api.bad_id")
    try:
        request = json.loads(body)
    except ValueError:
        raise ApiError(400, "api.bad_json") from None
    if not isinstance(request, dict) or not isinstance(request.get("version"), str) or "place_id" not in request:
        raise ApiError(400, "api.bad_place_id_body")
    choice = request["place_id"]
    if choice != matching.NEW and not (isinstance(choice, str) and PLACE_ID.fullmatch(choice)):
        raise ApiError(400, "api.bad_place_id", value=tr.show(choice))
    n = int(number)
    with tr.clip_lock(clip_id):
        clip = current_clip(server, clip_id, request["version"], for_save=True)
        place = verified_place(clip, n)
        current = place.get("place_id")
        if choice != matching.NEW and server.places.get(choice) is None:
            raise ApiError(404, "api.as_is", message=tr.text("photo.no_place_db", place_id=tr.show(choice)))
        if current == choice:
            return {"version": request["version"], "place_id": choice, "saved": False}
        place["place_id"] = choice
        server.clips.save_fields(clip_id, {n - 1: {"place_id": choice}})
        return {"version": tr.clip_version(clip), "place_id": choice, "saved": True}


def verified_place(clip: dict, n: int) -> dict:
    """Place n of the clip, if it is verified and has no real place id yet (else the 4xx the page shows)."""
    places = clip["fields"]
    if not 1 <= n <= len(places) or not isinstance(places[n - 1], dict):
        raise ApiError(404, "api.as_is", message=tr.text("review.no_place", number=n, count=len(places)))
    place = places[n - 1]
    if not is_verified(place):
        raise ApiError(400, "api.id_not_verified")
    current = place.get("place_id")
    if isinstance(current, str) and PLACE_ID.fullmatch(current):
        raise ApiError(400, "api.id_already", place_id=current)
    return place


def new_place(server, body, clip_id: str, number: str) -> dict:
    """POST /api/clips/PP-002/places/1/new-place {\"version\"}: create a new place (a fresh tvna_p_ id) from this
    verified place and write its id into the clip, in one transaction, so Photo and Publish can proceed. One at a time,
    version-checked. Same guard rails as the place-id route: verified only, not already matched."""
    clip_of(server, clip_id)
    try:
        request = json.loads(body)
    except ValueError:
        raise ApiError(400, "api.bad_json") from None
    if not isinstance(request, dict) or not isinstance(request.get("version"), str):
        raise ApiError(400, "api.bad_new_place_body")
    n = int(number)
    if not MATCH_LOCK.acquire(blocking=False):   # keep 5c and this route from writing at the same moment
        raise ApiError(409, "api.match_busy")
    try:
        with tr.clip_lock(clip_id):
            clip = current_clip(server, clip_id, request["version"], for_save=True)
            place = verified_place(clip, n)
            if not text_or_none(place.get("place_name")):
                raise ApiError(400, "api.new_place_no_name")
            by_id = {}
            names = [place.get("place_name"), *as_list(place.get("place_name_alt"))]
            place_id = matching.new_place_entry(place, by_id)
            matching.remember(by_id[place_id], place, names, server.areas)
            place["place_id"] = place_id
            matching.write_all(server.places, [by_id[place_id]], {clip_id: {n - 1: {"place_id": place_id}}})
            return {"version": tr.clip_version(clip), "place_id": place_id, "saved": True}
    finally:
        MATCH_LOCK.release()


# --- Photos (stage 5d): manage a place's photos ---

def known_place(server, place_id: str) -> dict:
    """The place for a photo route: a bad id or a place that is not in the database is a 404."""
    if not PLACE_ID.fullmatch(place_id):
        raise ApiError(404, "api.bad_place_id", value=tr.show(place_id))
    try:
        return tvna_photos.get_place(server.places, place_id)
    except tr.PhotoError as e:
        raise ApiError(404, "api.as_is", message=str(e)) from None


def get_place_photos(server, body, place_id: str) -> dict:
    place = known_place(server, place_id)
    count, problems = tr.photo_problems(place)
    return {
        "place_id": place_id,
        "place_name": place.get("place_name"),
        "area": place.get("area"),
        "google_maps_url": place.get("google_maps_url"),
        "photos": tr.photos_of(place),
        "problems": problems,
        "count": count or 0,
        "max": tr.MAX_PHOTOS,
        "sources": tr.SOURCES,
    }


def photo_error(e: "tr.PhotoError") -> ApiError:
    return ApiError(409 if "changed" in str(e) else 400, "api.as_is", message=str(e))


def photo_answer(server, place_id: str, **extra) -> dict:
    place = tvna_photos.get_place(server.places, place_id)
    count, _ = tr.photo_problems(place)
    return {**extra, "photos": tr.photos_of(place), "count": count or 0, "max": tr.MAX_PHOTOS}


def add_place_photo(server, body, place_id: str) -> dict:
    known_place(server, place_id)
    try:
        request = json.loads(body)
    except ValueError:
        raise ApiError(400, "api.bad_json") from None
    if not isinstance(request, dict):
        raise ApiError(400, "api.bad_body")
    source = request.get("source") or "Google Maps"
    credit = tr.text_or_none(request.get("credit"))

    data = request.get("data")
    url = request.get("url")
    if data:
        if not isinstance(data, str):
            raise ApiError(400, "api.bad_image_data")
        if "," in data and data.startswith("data:"):
            _, b64_str = data.split(",", 1)
        else:
            b64_str = data
        try:
            image_bytes = base64.b64decode(b64_str, validate=True)
        except (binascii.Error, ValueError):
            raise ApiError(400, "api.bad_image_data") from None
        if len(image_bytes) > tr.IMAGE_MAX_BYTES:
            raise ApiError(400, "api.as_is", message=tr.text("photo.too_big", size=tr.size_mb(len(image_bytes))))
        with tempfile.NamedTemporaryFile(prefix="tvna-upload-", suffix=".img", delete=False) as tmp:
            tmp.write(image_bytes)
            tmp_path = Path(tmp.name)
        try:
            entry = tvna_photos.add_photo(server.places, place_id, str(tmp_path), source, credit)
        except tr.PhotoError as e:
            raise photo_error(e) from None
        finally:
            tmp_path.unlink(missing_ok=True)
    elif url:
        if not isinstance(url, str) or not url.startswith(("http://", "https://")):
            raise ApiError(400, "api.as_is", message=tr.text("check.bad_url", number=1, value=tr.show(url)))
        try:
            entry = tvna_photos.add_photo(server.places, place_id, url, source, credit)
        except tr.PhotoError as e:
            raise photo_error(e) from None
    else:
        raise ApiError(400, "api.no_image")
    return photo_answer(server, place_id, saved=True, entry=entry)


def remove_place_photo(server, body, place_id: str, number: str) -> dict:
    known_place(server, place_id)
    try:
        removed = tvna_photos.remove_photo(server.places, place_id, int(number))
    except tr.PhotoError as e:
        raise photo_error(e) from None
    return photo_answer(server, place_id, removed=removed)


def move_place_photo(server, body, place_id: str, number: str) -> dict:
    known_place(server, place_id)
    try:
        request = json.loads(body)
    except ValueError:
        raise ApiError(400, "api.bad_json") from None
    if not isinstance(request, dict) or "to" not in request:
        raise ApiError(400, "api.no_move_to", count=tr.MAX_PHOTOS)
    to = request["to"]
    if not isinstance(to, int) or isinstance(to, bool):
        raise ApiError(400, "api.no_move_to", count=tr.MAX_PHOTOS)
    try:
        photos = tvna_photos.move_photo(server.places, place_id, int(number), to)
    except tr.PhotoError as e:
        raise photo_error(e) from None
    return {"photos": photos, "count": len(photos), "max": tr.MAX_PHOTOS}


# --- Compare (the Publish step): a published place's row beside what a new clip says ---

def dedup_text(values) -> list:
    """Text values only; "" and null dropped, duplicates (capitals and spaces ignored) removed, the first kept."""
    out = []
    for value in values:
        value = text_or_none(value)
        if value and norm(value) not in {norm(x) for x in out}:
            out.append(value)
    return out


def compare_field(field: dict) -> dict:
    """The clip field's 8 team values in the final_dataset shape: three texts, five deduped text lists (a clip keeps
    price_range, area_description and opening_hours as single values; the published row keeps them as lists)."""
    out = {c: text_or_none(field.get(c)) for c in FINAL_TEAM_SCALARS}
    for c in FINAL_LIST_COLUMNS:
        out[c] = dedup_text(as_list(field.get(c)))
    return out


def new_values(published: dict, clip: dict) -> dict:
    """What the clip adds over the published row: a text field only when it has a value that differs, and for each
    list the items not in the published list yet (the ones the box highlights to add)."""
    out = {}
    for c in FINAL_TEAM_SCALARS:
        value = clip[c]
        out[c] = value if value and norm(value) != norm(published.get(c)) else None
    for c in FINAL_LIST_COLUMNS:
        have = {norm(x) for x in published.get(c) or []}
        out[c] = [v for v in clip[c] if norm(v) not in have]
    return out


def matched_field(clip: dict, n: int, place_id: str) -> dict:
    """Place n of the clip, when it is verified and matched to this exact place (else the 4xx the page shows)."""
    fields = clip["fields"]
    if not 1 <= n <= len(fields) or not isinstance(fields[n - 1], dict):
        raise ApiError(404, "api.as_is", message=tr.text("review.no_place", number=n, count=len(fields)))
    field = fields[n - 1]
    if not is_verified(field):
        raise ApiError(400, "api.id_not_verified")
    if field.get("place_id") != place_id:
        raise ApiError(400, "api.compare_wrong_place")
    return field


def place_compare(server, body, place_id: str) -> dict:
    """GET /api/places/<id>/compare?clip=PP-002&n=<place number>: the published row's 8 team fields (with popularity,
    photos, mentions and published_at) beside what this clip's matched field says, and the new values. Only for a
    verified field matched to a place that already has a published row."""
    if not PLACE_ID.fullmatch(place_id):
        raise ApiError(404, "api.bad_place_id", value=tr.show(place_id))
    asked = parse_qs(body.decode(), keep_blank_values=True)
    clip_id = (asked.get("clip") or [""])[0]
    n_text = (asked.get("n") or [""])[0]
    if not CLIP_ID.fullmatch(clip_id) or not n_text.isdigit():
        raise ApiError(400, "api.bad_compare")
    published = server.final.get(place_id)
    if published is None:
        raise ApiError(404, "api.compare_no_row")
    clip = compare_field(matched_field(clip_of(server, clip_id), int(n_text), place_id))
    return {"place_id": place_id, "published": published, "clip": clip, "new": new_values(published, clip)}


def clean_list(value, label: str) -> list:
    """A team list field (null -> []): text only, "" and null dropped, duplicates (caps/spaces ignored) removed."""
    if value is None:
        return []
    if not isinstance(value, list):
        raise ApiError(400, "api.compare_bad_field", field=label)
    return dedup_text(value)


def clean_category(value) -> list:
    """The category list: each a known category (field guide), else a 400."""
    items = clean_list(value, "category")
    bad = next((v for v in items if v not in CATEGORIES), None)
    if bad is not None:
        raise ApiError(400, "api.compare_bad_category", value=tr.show(bad))
    return items


def clean_area(value, areas) -> str | None:
    """One district, written exactly as in areas.json (null allowed); anything else is a 400."""
    text = text_or_none(value)
    if text is None:
        return None
    district = match_district(text, areas)
    if not district:
        raise ApiError(400, "api.compare_bad_area", value=tr.show(text))
    return district


def clean_maps(value) -> str | None:
    """The full Google Maps link with its place code (null allowed); a short Share link or a non-link is a 400."""
    url = text_or_none(value)
    if url is None:
        return None
    if not is_maps_link(url) or not has_maps_code(url):
        raise ApiError(400, "api.compare_bad_maps")
    return url


def clean_compare_fields(fields, areas) -> dict:
    """The 8 team fields the team chose, checked and normalised the way stage 6 would store them."""
    if not isinstance(fields, dict):
        raise ApiError(400, "api.bad_compare_body")
    return {
        "place_name": text_or_none(fields.get("place_name")),
        "area": clean_area(fields.get("area"), areas),
        "google_maps_url": clean_maps(fields.get("google_maps_url")),
        "category": clean_category(fields.get("category")),
        "price_range": clean_list(fields.get("price_range"), "price_range"),
        "area_description": clean_list(fields.get("area_description"), "area_description"),
        "opening_hours": clean_list(fields.get("opening_hours"), "opening_hours"),
        "menu_items": clean_list(fields.get("menu_items"), "menu_items"),
    }


def save_compare(server, body, place_id: str) -> dict:
    """POST /api/places/<id>/compare {"published_at", "fields": {...}}: save the 8 team-owned fields of a published
    row, guarded by published_at (409 if the row changed since the team read it, 404 if it is gone). Validates the
    district, the Google Maps link rule and the categories; "" -> null, lists deduped, removed items simply left out.
    Returns the saved row (final_display shape)."""
    if not PLACE_ID.fullmatch(place_id):
        raise ApiError(404, "api.bad_place_id", value=tr.show(place_id))
    try:
        request = json.loads(body)
    except ValueError:
        raise ApiError(400, "api.bad_json") from None
    if (not isinstance(request, dict) or not isinstance(request.get("published_at"), str)
            or not isinstance(request.get("fields"), dict)):
        raise ApiError(400, "api.bad_compare_body")
    fields = clean_compare_fields(request["fields"], server.areas)
    status, result = server.final.update_team_fields(place_id, fields, request["published_at"])
    if status == "missing":
        raise ApiError(404, "api.compare_no_row")
    if status == "stale":
        raise ApiError(409, "api.compare_stale")
    return {"place_id": place_id, "saved": True, "published": result}


ROUTES = [
    ("GET", re.compile(r"/api/clips"), list_clips),
    ("POST", re.compile(r"/api/clips/([^/]+)/places/([0-9]{1,4})/place-id"), set_place_id),
    ("POST", re.compile(r"/api/clips/([^/]+)/places/([0-9]{1,4})/new-place"), new_place),
    ("GET", re.compile(r"/api/clips/([^/]+)/preview"), preview_clip),
    ("GET", re.compile(r"/api/clips/([^/]+)"), read_one),
    ("POST", re.compile(r"/api/clips/([^/]+)/places/([0-9]{1,4})"), save_one),
    ("POST", re.compile(r"/api/match"), run_match),
    ("POST", re.compile(r"/api/publish"), run_publish),
    ("GET", re.compile(r"/api/texts"), texts),
    ("GET", re.compile(r"/api/choices"), choices),
    ("GET", re.compile(r"/api/places/([a-z0-9_]+)/photos"), get_place_photos),
    ("POST", re.compile(r"/api/places/([a-z0-9_]+)/photos"), add_place_photo),
    ("POST", re.compile(r"/api/places/([a-z0-9_]+)/photos/([0-9]{1,2})/remove"), remove_place_photo),
    ("POST", re.compile(r"/api/places/([a-z0-9_]+)/photos/([0-9]{1,2})/move"), move_place_photo),
    ("GET", re.compile(r"/api/places/([a-z0-9_]+)/compare"), place_compare),
    ("POST", re.compile(r"/api/places/([a-z0-9_]+)/compare"), save_compare),
    ("GET", re.compile(r"/api/places"), find_places),
]


class Handler(BaseHTTPRequestHandler):
    server_version = "tvna-review"
    sys_version = ""

    def do_GET(self):
        self.answer("GET")

    def do_POST(self):
        self.answer("POST")

    def answer(self, method: str) -> None:
        route = urlsplit(self.path).path
        try:
            body = self.read_body(route) if method == "POST" else urlsplit(self.path).query.encode()  # GET: its query
            self.check_from_here(method)
            if route.startswith("/api/"):
                try:
                    data = self.call_api_again(method, route, body)
                finally:
                    if method != "GET":
                        self.server.cache.clear()  # even a failed save may have changed some rows
                self.send(200, json.dumps(data, ensure_ascii=False).encode(), STATIC_TYPES[".json"])
            elif method != "GET":
                raise ApiError(405, "api.wrong_method", method=method)
            else:
                self.send_static(route)
        except ApiError as e:
            self.send(e.status, json.dumps({"error": str(e)}, ensure_ascii=False).encode(), STATIC_TYPES[".json"])
        except psycopg.Error as e:
            sys.stderr.write(f"error {type(e).__name__} on {method} {route}\n")
            self.send(503, json.dumps({"error": tr.text("api.db_error")}, ensure_ascii=False).encode(),
                      STATIC_TYPES[".json"])
        except Exception as e:  # one bad request must not stop the page for everyone
            sys.stderr.write(f"error {type(e).__name__} on {method} {route}\n")
            message = tr.text("api.server_error")
            self.send(500, json.dumps({"error": message}, ensure_ascii=False).encode(), STATIC_TYPES[".json"])

    def read_body(self, route: str = "") -> bytes:
        """The whole body is read before any answer, so the browser always gets it (no reset connection)."""
        length = self.headers.get("Content-Length", "0")
        if not (length.isascii() and length.isdigit()):
            raise ApiError(400, "api.bad_length")
        limit = MAX_PHOTO_BODY if route.endswith("/photos") else MAX_BODY
        if int(length) > limit:
            raise ApiError(413, "api.too_big", max=limit // 1024)
        return self.rfile.read(int(length))

    def check_from_here(self, method: str) -> None:
        """Refuse other websites: the Host must be this server (no DNS tricks), a browser's Origin must be this
        page, and a POST must be JSON (a form on another site can't send that without asking first)."""
        here = {f"{HOST}:{self.server.server_port}", f"localhost:{self.server.server_port}"}
        host = (self.headers.get("Host") or "").lower()
        origin = self.headers.get("Origin")
        if host not in here or (origin is not None and origin.lower() not in {f"http://{h}" for h in here}):
            raise ApiError(403, "api.not_local")
        content_type = (self.headers.get("Content-Type") or "").split(";")[0].strip().lower()
        if method == "POST" and content_type != "application/json":
            raise ApiError(403, "api.not_json_post")

    def call_api_again(self, method: str, route: str, body: bytes) -> dict:
        """call_api, but a dropped database connection is replaced. A read is tried once more on the new one; a save is
        not repeated (the person sees "try again" and the next click works)."""
        dead = getattr(self.server.clips, "conn", None)
        try:
            return self.call_api(method, route, body)
        except (psycopg.OperationalError, psycopg.InterfaceError):
            self.server.reconnect(dead)
            if method != "GET" or self.server.connect is None:
                raise  # a save is never repeated; with no way to reconnect, retrying hits the same dead connection
            return self.call_api(method, route, body)

    def call_api(self, method: str, route: str, body: bytes) -> dict:
        found = [(m, match, work) for m, pattern, work in ROUTES if (match := pattern.fullmatch(route))]
        if not found:
            raise ApiError(404, "api.no_route")
        for m, match, work in found:
            if m == method:
                return work(self.server, body, *match.groups())
        raise ApiError(405, "api.wrong_method", method=method)

    def send_static(self, route: str) -> None:
        name = unquote(route).lstrip("/") or "index.html"
        parts = Path(name).parts
        if ".." in parts or "\\" in name or "\0" in name:
            raise ApiError(404, "api.no_route")
        path = (self.server.static_dir / name).resolve()
        if not path.is_relative_to(self.server.static_dir) or not path.is_file() or path.suffix not in STATIC_TYPES:
            raise ApiError(404, "api.no_route")
        self.send(200, path.read_bytes(), STATIC_TYPES[path.suffix])

    def send(self, status: int, data: bytes, content_type: str) -> None:
        self.send_response(status)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(data)))
        for key, value in SECURITY_HEADERS.items():
            self.send_header(key, value)
        self.end_headers()
        self.wfile.write(data)

    def log_request(self, code="-", size="-"):
        """Only the method, the route and the code: never a body, a query or a name."""
        sys.stderr.write(f"{self.command} {urlsplit(self.path or '').path} {getattr(code, 'value', code)}\n")

    def log_message(self, format, *args):
        pass  # the default lines can hold the raw request


class ReviewServer(ThreadingHTTPServer):
    daemon_threads = True

    def __init__(self, port: int, clips, places, areas_file: Path, static_dir: Path = STATIC_DIR,
                 connect=None, final=None, cache_seconds: float = 0):
        self.clips = clips      # DbStore
        self.places = places    # PlaceStore
        self._final = final     # FinalDatasetStore for tests; None -> built on the live place connection
        self.connect = connect  # opens a new database connection when the old one dies (None: no reconnect)
        self.reconnect_lock = threading.Lock()
        self.cache_seconds = cache_seconds  # 0 = always read the database (tests); run() passes CACHE_SECONDS
        self.cache = {}         # name -> (time, value): places and published rows, read often and changed rarely
        self.static_dir = Path(static_dir).resolve()
        self.areas_file = Path(areas_file).resolve()
        self.areas = load_areas(areas_file)
        super().__init__((HOST, port), Handler)

    @property
    def final(self) -> FinalDatasetStore:
        """The published rows (tvna.final_dataset). Built on the place store's live connection, so a reconnect
        reaches it too; a test can pass its own store to ReviewServer(final=...)."""
        return self._final if self._final is not None else FinalDatasetStore(self.places.conn)

    def cached(self, name: str, read):
        """read() at most once per cache_seconds. Any save through this page clears it (Handler.answer), so only
        a teammate's change can show up late."""
        found = self.cache.get(name)
        if found and time.monotonic() - found[0] < self.cache_seconds:
            return found[1]
        value = read()
        self.cache[name] = (time.monotonic(), value)
        return value

    def reconnect(self, dead) -> None:
        """Replace the connection that just failed, so the next request works. Two requests failing together
        reconnect once: the second sees the new connection already in place."""
        if self.connect is None:
            return
        with self.reconnect_lock:
            if self.clips.conn is not dead:
                return
            stores = (self.clips, self.places)
            fresh = []
            try:
                for _ in stores:
                    conn = self.connect()
                    fresh.append(conn)
                    conn.autocommit = True
            except psycopg.Error:
                for conn in fresh:  # swap both or neither: the stores must never end on different connections
                    try:
                        conn.close()
                    except psycopg.Error:
                        pass
                raise
            for store, conn in zip(stores, fresh):
                old, store.conn = store.conn, conn
                try:
                    old.close()
                except psycopg.Error:
                    pass


def main():
    ap = argparse.ArgumentParser(description="The review page, on this computer only.")
    ap.add_argument("--port", type=int, default=DEFAULT_PORT)
    ap.add_argument("--areas", type=Path, default=AREAS_FILE)
    args = ap.parse_args()
    try:
        with clip_store(connect_db) as clips, place_store(connect_db) as places:
            run(args, clips, places, connect_db)
    except psycopg.Error as e:
        sys.exit(f"Database error: {e}\nStopped.")


def run(args, clips, places, connect=None):
    try:
        server = ReviewServer(args.port, clips, places, args.areas, connect=connect, cache_seconds=CACHE_SECONDS)
    except OSError:
        sys.exit(tr.text("app.port_busy", port=args.port, other=args.port + 1))
    print(tr.text("app.started", url=f"http://{HOST}:{server.server_port}/"), flush=True)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print(tr.text("app.stopped"))
    finally:
        server.server_close()


if __name__ == "__main__":
    main()
