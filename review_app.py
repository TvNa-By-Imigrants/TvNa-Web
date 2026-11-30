#!/usr/bin/env python3
"""Step R: the review page's local server. Serves the page in review/ and a small JSON API, so the team can do
5b, 5c and 5d in a browser instead of editing JSON. Only on this computer (127.0.0.1); saves go through tvna_review,
with the same checks as stage5b_validate_clips.py and stage5d_add_photo.py. Every message is in review/texts_en.json.

API:
    GET  /api/clips                              every clip: id, caption start, its places with group, photo count,
                                                 published and problem count
    GET  /api/clips/PP-002                       one clip, its version, and each place's problems and next step
    POST /api/clips/PP-002/places/1              {"version": "...", "changes": {...}} -> the saved place
    POST /api/clips/PP-002/places/1/place-id     {"version": "...", "place_id": "tvna_p_0001" | "new"}
    POST /api/clips/PP-002/places/1/new-place    {"version": "..."} -> a new place file + its id, written into the clip
    POST /api/match                              {"from", "to", "apply": bool} -> match report
    POST /api/publish                            build the whole dataset (stage 6) to --dataset -> {ok, output, error}
    GET  /api/places/tvna_p_0001/photos          place photos, problems and count
    POST /api/places/tvna_p_0001/photos          {"url" | "data", "source", "credit"} -> new photo entry
    POST /api/places/tvna_p_0001/photos/1/remove remove photo 1
    POST /api/places/tvna_p_0001/photos/2/move   {"to": 1} -> reordered photos
    GET  /api/places?q=name&maps=link            place files that may be the same place, each with its photo count
    GET  /api/texts                              review/texts_en.json
    GET  /api/choices                            districts, categories, statuses, reviewers

Usage:
    python review_app.py [--port 8765] [--clips-dir data/clips] [--places-dir data/places]
                         [--areas data/reference/areas.json] [--dataset data/results/final_dataset.json]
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
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, unquote, urlsplit

import stage5c_match_places as s5c
import tvna_review as tr
from stage4_extract_places import split_transcript
from stage5b_validate_clips import check_place, still_to_do
from tvna_common import (AREAS_FILE, BASE_DIR, CATEGORIES, CLIPS_DIR, FINAL_DATASET_FILE, PLACE_ID, PLACES_DIR, as_list,
                         display_path, is_verified, load_areas, load_json, load_places, name_key, name_score,
                         place_file, save_json, text_or_none)

HOST = "127.0.0.1"
DEFAULT_PORT = 8765
STATIC_DIR = BASE_DIR / "review"
STATIC_TYPES = {".html": "text/html; charset=utf-8", ".js": "text/javascript; charset=utf-8",
                ".css": "text/css; charset=utf-8", ".json": "application/json; charset=utf-8",
                ".svg": "image/svg+xml", ".woff2": "font/woff2"}
MAX_BODY = 64 * 1024
MAX_PHOTO_BODY = 30 * 1024 * 1024  # up to 20 MB raw photo in base64
CAPTION_CHARS = 100
CLIP_ID = re.compile(r"PP-[0-9]+")  # ASCII digits only: the id becomes a file name
SEARCH_LIMIT = 10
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
        return {"group": "problems", "problems": [tr.text("api.not_a_place")], "next_step": None}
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
    return {"group": group, "problems": problems, "next_step": still_to_do(place) if group == "to_review" else None}


def caption_start(clip: dict):
    source = clip.get("source")
    caption = text_or_none(source.get("caption")) if isinstance(source, dict) else None
    return caption[:CAPTION_CHARS] if caption else None


def real_place_id(value):
    """A place_id only if it is a real id (tvna_p_XXXX), not "new", null, or anything else."""
    return value if isinstance(value, str) and PLACE_ID.fullmatch(value) else None


def published_ids(server) -> set:
    """The place_ids already in the dataset (so a published place drops off the review list). Missing or broken
    dataset -> no published places, never a crash."""
    try:
        data = load_json(server.dataset_file)
    except (OSError, ValueError):
        return set()
    if not isinstance(data, list):
        return set()
    return {r["place_id"] for r in data if isinstance(r, dict) and isinstance(r.get("place_id"), str)}


def photo_counts(server) -> dict:
    """place_id -> photo count, for the place files that exist (count None when a file's photos are unreadable).
    A broken place folder -> no counts, so every photo_count is null; the list still loads."""
    try:
        places = load_places(server.places_dir)
    except (OSError, ValueError):
        return {}
    counts = {}
    for place in places:
        place_id = place.get("place_id")
        if isinstance(place_id, str):
            counts[place_id] = tr.photo_problems(place)[0]
    return counts


def clip_summary(path: Path, areas, published, counts) -> dict:
    try:
        clip = load_json(path)
    except json.JSONDecodeError as e:
        return {"clip_id": path.stem, "error": tr.text("api.broken_clip", file=path.name, line=e.lineno, column=e.colno)}
    except (OSError, ValueError) as e:
        return {"clip_id": path.stem, "error": tr.text("review.cant_read", file=display_path(path), reason=e)}
    if not isinstance(clip, dict):
        return {"clip_id": path.stem, "error": tr.text("api.not_clip", file=display_path(path))}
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
                           "published": bool(real) and real in published,
                           "group": info["group"], "problems": len(info["problems"])})
    return {"clip_id": path.stem, "caption": caption_start(clip), "places": places}


def list_clips(server, body) -> dict:
    paths = [p for p in server.clips_dir.glob("PP-*.json") if CLIP_ID.fullmatch(p.stem)]
    paths.sort(key=lambda p: int(p.stem[3:]))
    published, counts = published_ids(server), photo_counts(server)
    return {"clips": [clip_summary(p, server.areas, published, counts) for p in paths]}


def clip_path(server, clip_id: str) -> Path:
    """Only PP-NNN files straight in the clips folder (not duplicates/, nothing outside)."""
    if not CLIP_ID.fullmatch(clip_id):
        raise ApiError(404, "api.bad_id")
    path = server.clips_dir / f"{clip_id}.json"
    if not path.is_file():
        raise ApiError(404, "api.no_clip", clip_id=clip_id, folder=display_path(server.clips_dir))
    return path


def read_one(server, body, clip_id: str) -> dict:
    try:
        raw, clip = tr.read_clip(clip_path(server, clip_id))
    except tr.ReviewError as e:
        raise ApiError(422, "api.as_is", message=str(e)) from None
    places = [{"number": n, **place_status(p, server.areas)} for n, p in enumerate(clip["fields"], 1)]
    return {"clip": clip, "version": tr.file_version(raw), "places": places, "segments": segments(clip)}


def segments(clip: dict) -> list:
    """The transcript in the numbered sentences stage 4 gave Gemini, so segment_ids can be shown."""
    stt = clip.get("stt")
    transcript = text_or_none(stt.get("transcript")) if isinstance(stt, dict) else None
    return split_transcript(transcript) if transcript else []


def save_one(server, body, clip_id: str, number: str) -> dict:
    path = clip_path(server, clip_id)
    try:
        request = json.loads(body)
    except ValueError:
        raise ApiError(400, "api.bad_json") from None
    if not isinstance(request, dict) or not isinstance(request.get("version"), str) or "changes" not in request:
        raise ApiError(400, "api.bad_body")
    try:
        result = tr.save_review(path, int(number), request["changes"], request["version"], server.areas)
    except tr.StaleVersion as e:
        raise ApiError(409, "api.as_is", message=str(e)) from None
    except tr.ReviewError as e:
        raise ApiError(400, "api.as_is", message=str(e)) from None
    info = place_status(result["place"], server.areas)
    return {**result, "group": info["group"], "next_step": info["next_step"]}


def texts(server, body) -> dict:
    return load_json(tr.TEXTS_FILE)


def choices(server, body) -> dict:
    return {"areas": server.areas, "categories": CATEGORIES, "statuses": tr.PERSON_STATUSES,
            "reviewers": tr.REVIEWERS}


def names_of(place: dict) -> list:
    return [n for n in [place.get("place_name"), *as_list(place.get("aliases"))] if isinstance(n, str)]


def contained(a: str, b: str) -> bool:
    return min(len(a), len(b)) >= CONTAINED_MIN and (a in b or b in a)


def likeness(place: dict, names: list, link) -> dict:
    """How much a place file looks like the place being reviewed: the same Maps link (as typed: short links are
    not opened, so no internet), or names alike as in stage 5c (score, or one name inside the other)."""
    if link and text_or_none(place.get("google_maps_url")) == link:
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
    try:
        places = load_places(server.places_dir)
    except ValueError as e:
        raise ApiError(422, "api.as_is", message=str(e)) from None
    found = []
    for place in places:
        alike = likeness(place, names, link)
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


def clip_bound(value) -> "int | None":
    """A \"from\"/\"to\" clip number: a whole number 1 or more, or null for no end."""
    if value is None:
        return None
    if not isinstance(value, int) or isinstance(value, bool) or value < 1:
        raise ApiError(400, "api.bad_range")
    return value


def clips_in_range(server, low, high) -> list:
    """The PP-NNN clip files in the folder whose number is within [low, high] (null = open end), sorted."""
    paths = [p for p in server.clips_dir.glob("PP-*.json") if CLIP_ID.fullmatch(p.stem)]
    chosen = [p for p in paths if (low is None or int(p.stem[3:]) >= low) and (high is None or int(p.stem[3:]) <= high)]
    chosen.sort(key=lambda p: int(p.stem[3:]))
    return chosen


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
    return {"applied": result["applied"], "place_notes": result["place_notes"],
            "maps_problems": result["maps_problems"], "skipped": result["skipped"], "groups": groups}


def run_match(server, body) -> dict:
    """POST /api/match {\"from\", \"to\", \"apply\"}: run stage 5c on the clip range. apply=false previews (saves
    nothing); apply=true saves, like the command. The old results/places.json is never touched from here."""
    try:
        request = json.loads(body or b"{}")
    except ValueError:
        raise ApiError(400, "api.bad_json") from None
    if not isinstance(request, dict):
        raise ApiError(400, "api.bad_match")
    low, high = clip_bound(request.get("from")), clip_bound(request.get("to"))
    apply = request.get("apply") is True
    if not MATCH_LOCK.acquire(blocking=False):
        raise ApiError(409, "api.match_busy")
    try:
        paths = clips_in_range(server, low, high)
        try:
            result = s5c.match_clips(paths, server.places_dir, server.areas, apply=apply)
        except s5c.MatchError as e:
            raise ApiError(422, "api.as_is", message=str(e)) from None
        return match_response(result)
    finally:
        MATCH_LOCK.release()


PUBLISH_LOCK = threading.Lock()  # one build at a time (stage 6 writes the whole dataset file)
STAGE6 = BASE_DIR / "stage6_build_final_dataset.py"


def run_publish(server, body) -> dict:
    """POST /api/publish: build the whole website dataset (stage 6) to server.dataset_file, exactly like the command.
    Safe to run twice; a place with no photo is left out (its clip stays on the list). Returns the build's output."""
    try:
        request = json.loads(body or b"{}")
    except ValueError:
        raise ApiError(400, "api.bad_json") from None
    if not isinstance(request, dict):
        raise ApiError(400, "api.bad_body")
    if not PUBLISH_LOCK.acquire(blocking=False):
        raise ApiError(409, "api.publish_busy")
    try:
        paths = [str(p) for p in server.clips_dir.glob("PP-*.json") if CLIP_ID.fullmatch(p.stem)]
        if not paths:
            raise ApiError(422, "api.publish_no_clips")
        proc = subprocess.run(
            [sys.executable, str(STAGE6), *sorted(paths), "--places-dir", str(server.places_dir),
             "--areas", str(server.areas_file), "--output", str(server.dataset_file)],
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
    path = clip_path(server, clip_id)
    try:
        request = json.loads(body)
    except ValueError:
        raise ApiError(400, "api.bad_json") from None
    if not isinstance(request, dict) or not isinstance(request.get("version"), str) or "place_id" not in request:
        raise ApiError(400, "api.bad_place_id_body")
    choice = request["place_id"]
    if choice != s5c.NEW and not (isinstance(choice, str) and PLACE_ID.fullmatch(choice)):
        raise ApiError(400, "api.bad_place_id", value=tr.show(choice))
    n = int(number)
    with tr.file_lock(path):
        try:
            raw, clip = tr.read_clip(path)
        except tr.ReviewError as e:
            raise ApiError(422, "api.as_is", message=str(e)) from None
        if request["version"] != tr.file_version(raw):
            raise ApiError(409, "api.as_is", message=tr.text("review.changed", file=display_path(path)))
        places = clip["fields"]
        if not 1 <= n <= len(places) or not isinstance(places[n - 1], dict):
            raise ApiError(404, "api.as_is", message=tr.text("review.no_place", number=n, count=len(places)))
        place = places[n - 1]
        if not is_verified(place):
            raise ApiError(400, "api.id_not_verified")
        current = place.get("place_id")
        if isinstance(current, str) and PLACE_ID.fullmatch(current):
            raise ApiError(400, "api.id_already", place_id=current)
        if choice != s5c.NEW and not place_file(server.places_dir, choice).is_file():
            raise ApiError(404, "api.id_no_file", place_id=choice,
                           file=display_path(place_file(server.places_dir, choice)))
        if current == choice:
            return {"version": request["version"], "place_id": choice, "saved": False}
        place["place_id"] = choice
        save_json(path, clip)
        return {"version": tr.file_version(path.read_bytes()), "place_id": choice, "saved": True}


def new_place(server, body, clip_id: str, number: str) -> dict:
    """POST /api/clips/PP-002/places/1/new-place {\"version\"}: create a new place file (the next tvna_p_XXXX) from
    this verified place and write its id into the clip, so Photo and Publish can proceed. One at a time (5c numbers
    the ids), version-checked. Same guard rails as the place-id route: verified only, not already matched."""
    path = clip_path(server, clip_id)
    try:
        request = json.loads(body)
    except ValueError:
        raise ApiError(400, "api.bad_json") from None
    if not isinstance(request, dict) or not isinstance(request.get("version"), str):
        raise ApiError(400, "api.bad_new_place_body")
    n = int(number)
    if not MATCH_LOCK.acquire(blocking=False):   # 5c numbers new places; two at once would clash
        raise ApiError(409, "api.match_busy")
    try:
        with tr.file_lock(path):
            try:
                raw, clip = tr.read_clip(path)
            except tr.ReviewError as e:
                raise ApiError(422, "api.as_is", message=str(e)) from None
            if request["version"] != tr.file_version(raw):
                raise ApiError(409, "api.as_is", message=tr.text("review.changed", file=display_path(path)))
            places = clip["fields"]
            if not 1 <= n <= len(places) or not isinstance(places[n - 1], dict):
                raise ApiError(404, "api.as_is", message=tr.text("review.no_place", number=n, count=len(places)))
            place = places[n - 1]
            if not is_verified(place):
                raise ApiError(400, "api.id_not_verified")
            current = place.get("place_id")
            if isinstance(current, str) and PLACE_ID.fullmatch(current):
                raise ApiError(400, "api.id_already", place_id=current)
            if not text_or_none(place.get("place_name")):
                raise ApiError(400, "api.new_place_no_name")
            try:
                by_id = {e["place_id"]: e for e in load_places(server.places_dir)}
            except (OSError, ValueError) as e:
                raise ApiError(422, "api.as_is", message=str(e)) from None
            names = [place.get("place_name"), *as_list(place.get("place_name_alt"))]
            place_id = s5c.new_place_entry(place, by_id)
            s5c.remember(by_id[place_id], place, names, server.areas)
            save_json(place_file(server.places_dir, place_id), by_id[place_id])
            place["place_id"] = place_id
            save_json(path, clip)
            return {"version": tr.file_version(path.read_bytes()), "place_id": place_id, "saved": True}
    finally:
        MATCH_LOCK.release()


# --- Photos (stage 5d): manage photos for a place file ---

def get_place_photos(server, body, place_id: str) -> dict:
    if not PLACE_ID.fullmatch(place_id):
        raise ApiError(404, "api.bad_place_id", value=tr.show(place_id))
    if not place_file(server.places_dir, place_id).is_file():
        raise ApiError(404, "api.id_no_file", place_id=place_id,
                       file=display_path(place_file(server.places_dir, place_id)))
    try:
        _, _, place = tr.read_place(place_id, server.places_dir)
    except tr.PhotoError as e:
        raise ApiError(422, "api.as_is", message=str(e)) from None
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


def add_place_photo(server, body, place_id: str) -> dict:
    if not PLACE_ID.fullmatch(place_id):
        raise ApiError(404, "api.bad_place_id", value=tr.show(place_id))
    if not place_file(server.places_dir, place_id).is_file():
        raise ApiError(404, "api.id_no_file", place_id=place_id,
                       file=display_path(place_file(server.places_dir, place_id)))
    try:
        request = json.loads(body)
    except ValueError:
        raise ApiError(400, "api.bad_json") from None
    if not isinstance(request, dict):
        raise ApiError(400, "api.bad_body")
    source = request.get("source") or "Google Maps"
    credit = tr.text_or_none(request.get("credit"))
    if not credit:
        raise ApiError(400, "api.as_is", message=tr.text("photo.no_credit"))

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
            entry = tr.add_photo(place_id, str(tmp_path), source, credit, server.places_dir)
        except tr.PhotoError as e:
            status = 409 if "changed" in str(e) else 400
            raise ApiError(status, "api.as_is", message=str(e)) from None
        finally:
            tmp_path.unlink(missing_ok=True)
    elif url:
        if not isinstance(url, str) or not url.startswith(("http://", "https://")):
            raise ApiError(400, "api.as_is", message=tr.text("check.bad_url", number=1, value=tr.show(url)))
        try:
            entry = tr.add_photo(place_id, url, source, credit, server.places_dir)
        except tr.PhotoError as e:
            status = 409 if "changed" in str(e) else 400
            raise ApiError(status, "api.as_is", message=str(e)) from None
    else:
        raise ApiError(400, "api.no_image")

    _, _, place = tr.read_place(place_id, server.places_dir)
    count, _ = tr.photo_problems(place)
    return {
        "saved": True,
        "entry": entry,
        "photos": tr.photos_of(place),
        "count": count or 0,
        "max": tr.MAX_PHOTOS,
    }


def remove_place_photo(server, body, place_id: str, number: str) -> dict:
    if not PLACE_ID.fullmatch(place_id):
        raise ApiError(404, "api.bad_place_id", value=tr.show(place_id))
    if not place_file(server.places_dir, place_id).is_file():
        raise ApiError(404, "api.id_no_file", place_id=place_id,
                       file=display_path(place_file(server.places_dir, place_id)))
    try:
        removed = tr.remove_photo(place_id, int(number), server.places_dir)
    except tr.PhotoError as e:
        status = 409 if "changed" in str(e) else 400
        raise ApiError(status, "api.as_is", message=str(e)) from None
    _, _, place = tr.read_place(place_id, server.places_dir)
    count, _ = tr.photo_problems(place)
    return {
        "removed": removed,
        "photos": tr.photos_of(place),
        "count": count or 0,
        "max": tr.MAX_PHOTOS,
    }


def move_place_photo(server, body, place_id: str, number: str) -> dict:
    if not PLACE_ID.fullmatch(place_id):
        raise ApiError(404, "api.bad_place_id", value=tr.show(place_id))
    if not place_file(server.places_dir, place_id).is_file():
        raise ApiError(404, "api.id_no_file", place_id=place_id,
                       file=display_path(place_file(server.places_dir, place_id)))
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
        photos = tr.move_photo(place_id, int(number), to, server.places_dir)
    except tr.PhotoError as e:
        status = 409 if "changed" in str(e) else 400
        raise ApiError(status, "api.as_is", message=str(e)) from None
    return {
        "photos": photos,
        "count": len(photos),
        "max": tr.MAX_PHOTOS,
    }


ROUTES = [
    ("GET", re.compile(r"/api/clips"), list_clips),
    ("POST", re.compile(r"/api/clips/([^/]+)/places/([0-9]{1,4})/place-id"), set_place_id),
    ("POST", re.compile(r"/api/clips/([^/]+)/places/([0-9]{1,4})/new-place"), new_place),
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
                self.send(200, json.dumps(self.call_api(method, route, body), ensure_ascii=False).encode(),
                          STATIC_TYPES[".json"])
            elif method != "GET":
                raise ApiError(405, "api.wrong_method", method=method)
            else:
                self.send_static(route)
        except ApiError as e:
            self.send(e.status, json.dumps({"error": str(e)}, ensure_ascii=False).encode(), STATIC_TYPES[".json"])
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

    def __init__(self, port: int, clips_dir: Path, areas_file: Path, static_dir: Path = STATIC_DIR,
                 places_dir: Path = PLACES_DIR, dataset_file: Path = FINAL_DATASET_FILE):
        self.clips_dir = Path(clips_dir).resolve()
        self.places_dir = Path(places_dir).resolve()
        self.static_dir = Path(static_dir).resolve()
        self.dataset_file = Path(dataset_file).resolve()
        self.areas_file = Path(areas_file).resolve()
        self.areas = load_areas(areas_file)
        super().__init__((HOST, port), Handler)


def main():
    ap = argparse.ArgumentParser(description="The review page, on this computer only.")
    ap.add_argument("--port", type=int, default=DEFAULT_PORT)
    ap.add_argument("--clips-dir", type=Path, default=CLIPS_DIR)
    ap.add_argument("--places-dir", type=Path, default=PLACES_DIR)
    ap.add_argument("--areas", type=Path, default=AREAS_FILE)
    ap.add_argument("--dataset", type=Path, default=FINAL_DATASET_FILE)
    args = ap.parse_args()
    if not args.clips_dir.is_dir():
        sys.exit(tr.text("app.no_clips_dir", folder=display_path(args.clips_dir)))
    try:
        server = ReviewServer(args.port, args.clips_dir, args.areas, places_dir=args.places_dir,
                              dataset_file=args.dataset)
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
