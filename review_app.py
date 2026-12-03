#!/usr/bin/env python3
"""Step R: the review page's local server. Serves the page in review/ and a small JSON API, so the team can do
5b, 5c and 5d in a browser instead of editing JSON. Only on this computer (127.0.0.1); saves go through tvna_review,
with the same checks as stage5b_validate_clips.py and stage5d_add_photo.py. Every message is in review/texts_en.json.

API:
    POST /api/bulk                               {"text": "...", "action": "check"|"create"} -> stage 1 on a link file
    POST /api/prepare                            {"clip_ids": [...]} -> run stages 2-4 in the background
    GET  /api/prepare                            progress and output of that run
    GET  /api/clips                              every clip: id, caption start, its places with group and problem count
    GET  /api/clips/PP-002                       one clip, its version, and each place's problems and next step
    POST /api/clips/PP-002/places/1              {"version": "...", "changes": {...}} -> the saved place
    POST /api/clips/PP-002/places/1/place-id     {"version": "...", "place_id": "tvna_p_0001" | "new"}
    POST /api/match                              {"from", "to", "apply": bool} -> match report
    GET  /api/places/tvna_p_0001/photos          place photos, problems and count
    POST /api/places/tvna_p_0001/photos          {"url" | "data", "source", "credit"} -> new photo entry
    POST /api/places/tvna_p_0001/photos/1/remove remove photo 1
    POST /api/places/tvna_p_0001/photos/2/move   {"to": 1} -> reordered photos
    GET  /api/places?q=name&maps=link            place files that may be the same place, each with its photo count
    GET  /api/places/all                        every place file with its photo count (Photos page)
    GET  /api/publish                            summary for the Publish page
    POST /api/publish                            build final_dataset.json (an empty result keeps the old file)
    GET  /api/texts                              review/texts_en.json
    GET  /api/choices                            districts, categories, statuses, reviewers

Usage:
    python review_app.py [--port 8765] [--clips-dir data/clips] [--places-dir data/places] [--areas data/reference/areas.json]
                         [--output data/results/final_dataset.json]
"""
import argparse
import base64
import binascii
import json
import re
import shutil
import subprocess
import sys
import tempfile
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, unquote, urlsplit

import stage5c_match_places as s5c
import stage6_build_final_dataset as s6
import tvna_review as tr
from stage4_extract_places import split_transcript
from stage5b_validate_clips import check_place, still_to_do
from tvna_common import (AREAS_FILE, AUDIO_DIR, BASE_DIR, CATEGORIES, CLIPS_DIR, FINAL_DATASET_FILE,
                         GEMINI_ANSWERS_DIR, PLACE_ID, PLACES_DIR, as_list, display_path, is_verified, load_areas,
                         load_json, load_places, name_key, name_score, place_file, save_json, text_or_none)

HOST = "127.0.0.1"
DEFAULT_PORT = 8765
STATIC_DIR = BASE_DIR / "review"
STATIC_TYPES = {".html": "text/html; charset=utf-8", ".js": "text/javascript; charset=utf-8",
                ".css": "text/css; charset=utf-8", ".json": "application/json; charset=utf-8",
                ".svg": "image/svg+xml"}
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


def clip_summary(path: Path, areas) -> dict:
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
            places.append({"number": number, "place_name": place.get("place_name"),
                           "verification_status": place.get("verification_status"),
                           "group": info["group"], "problems": len(info["problems"])})
    return {"clip_id": path.stem, "caption": caption_start(clip), "places": places}


def list_clips(server, body) -> dict:
    paths = [p for p in server.clips_dir.glob("PP-*.json") if CLIP_ID.fullmatch(p.stem)]
    paths.sort(key=lambda p: int(p.stem[3:]))
    return {"clips": [clip_summary(p, server.areas) for p in paths]}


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


def place_entry(place: dict, **extra) -> dict:
    """A place file as the review cards show it (with its photo count). One shape for search, suggestions and the
    Photos page, so the three can't drift apart."""
    count, _ = tr.photo_problems(place)
    return {"place_id": place["place_id"], "place_name": place.get("place_name"),
            "aliases": names_of(place)[1:], "area": place.get("area"),
            "google_maps_url": place.get("google_maps_url"), "photos": count, **extra}


def list_places(server, body) -> dict:
    """Every place file with its photo count, for the Photos page (the name search needs a query; this doesn't)."""
    try:
        places = load_places(server.places_dir)
    except ValueError as e:
        raise ApiError(422, "api.as_is", message=str(e)) from None
    return {"places": [place_entry(p, why=None, score=0) for p in sorted(places, key=lambda p: p["place_id"])]}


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
            found.append(place_entry(place, **alike))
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
    return place_entry(place)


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


# --- Publish (stage 6): build the website's final_dataset.json ---

def publish_summary(server, body) -> dict:
    """Counts for the Publish page: place files with a good photo vs. without, and the current website file."""
    try:
        places = load_places(server.places_dir)
    except ValueError as e:
        raise ApiError(422, "api.as_is", message=str(e)) from None
    ready = 0
    for place in places:
        count, problems = tr.photo_problems(place)
        if count and not problems:
            ready += 1
    try:
        current = load_json(server.output_file)
    except (OSError, ValueError):
        current = None
    return {"ready": ready, "need_photos": len(places) - ready, "clips": len(clips_in_range(server, None, None)),
            "current": len(current) if isinstance(current, list) else 0,
            "output": display_path(server.output_file)}


def run_publish(server, body) -> dict:
    """POST /api/publish: build the dataset from all clips, like the command. An empty result keeps the old file."""
    paths = clips_in_range(server, None, None)
    if not paths:
        raise ApiError(422, "api.as_is", message=tr.text("publish.no_clips", folder=display_path(server.clips_dir)))
    try:
        with tr.file_lock(server.output_file):
            data = s6.build_dataset(paths, server.places_dir, server.areas, server.output_file)
    except s6.PublishError as e:
        raise ApiError(422, "api.as_is", message=str(e)) from None
    return {"built": not data["kept"], "count": len(data["result"]), "warnings": data["warnings"],
            "output": display_path(data["output"])}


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


# --- Prepare a clip that has no places yet (stages 2-4), from the Clean page ---

PREPARE_STEPS = ["stage2_get_audio.py", "stage3_transcribe.py", "stage4_extract_places.py"]
PREPARE_TIMEOUT = 1800  # one stage can wait on Gemini for a while
PREPARE_LOCK = threading.Lock()  # one preparation at a time (it writes the same clip files)
PREPARE_STATE = {"running": False, "clip_id": None, "clips": [], "stage": None, "current": 0,
                 "total": len(PREPARE_STEPS), "output": [], "error": None}


def run_script(script: str, *args, timeout: int = PREPARE_TIMEOUT) -> subprocess.CompletedProcess:
    """Run a pipeline stage the same way the command does; no shell, so input can't become a command."""
    command = [sys.executable, str(BASE_DIR / script), *(str(a) for a in args)]
    try:
        return subprocess.run(command, cwd=BASE_DIR, capture_output=True, text=True, timeout=timeout)
    except subprocess.TimeoutExpired:
        return subprocess.CompletedProcess(command, 1, "", f"{script} took over {timeout} s. "
                                                           "Check the link and try again.")


# --- Bulk links from a text file: stage 1, without pasting them into the page ---

BULK_LIMIT = 200     # links in one file


def bulk_links(server, body) -> dict:
    """POST /api/bulk {\"text\": ..., \"action\": \"check\"|\"create\"}: run stage 1 on a temporary link file.
    The browser reads the .txt file and sends its text, so nothing is uploaded to a server directory."""
    try:
        request = json.loads(body)
    except ValueError:
        raise ApiError(400, "api.bad_json") from None
    text = request.get("text") if isinstance(request, dict) else None
    action = request.get("action") if isinstance(request, dict) else None
    if not isinstance(text, str) or action not in ("check", "create"):
        raise ApiError(400, "bulk.bad_file")
    # Same rule as stage 1's --from-file: blank and # lines ignored, text after the link ignored.
    links = [line.split()[0] for line in text.splitlines()
             if line.strip() and not line.strip().startswith("#")]
    if not 1 <= len(links) <= BULK_LIMIT or not all(0 < len(link) <= 500 for link in links):
        raise ApiError(400, "bulk.bad_file", max=BULK_LIMIT)
    with tempfile.NamedTemporaryFile("w", prefix="tvna-bulk-", suffix=".txt", delete=False, encoding="utf-8") as tmp:
        tmp.write("\n".join(links) + "\n")
        path = Path(tmp.name)
    try:
        args = ["--from-file", str(path), "--clips-dir", str(server.clips_dir)]
        if action == "check":
            args.append("--check-only")
        done = run_script("stage1_new_clip.py", *args)
    finally:
        path.unlink(missing_ok=True)
    output = ((done.stdout or "") + (done.stderr or "")).strip()
    ids = sorted(set(re.findall(r"PP-\d{3,}", done.stdout or "")))
    return {"ok": done.returncode == 0, "action": action, "links": len(links), "output": output, "clip_ids": ids}


def prepare_options(script: str, server) -> list:
    if script in PREPARE_STEPS[:2]:
        return ["--audio-dir", str(server.audio_dir)]
    return ["--answers-dir", str(server.answers_dir)]


def prepare_worker(clips: list, server) -> None:
    """Run audio, transcript and places for one or several clips; publish progress for the page to poll."""
    state = PREPARE_STATE
    paths = [server.clips_dir / f"{clip_id}.json" for clip_id in clips]
    try:
        for number, script in enumerate(PREPARE_STEPS, 1):
            state["stage"], state["current"] = script, number
            done = run_script(script, *paths, *prepare_options(script, server), timeout=PREPARE_TIMEOUT)
            out = (done.stdout or "").strip()
            if out:
                state["output"].append(f"--- {script} ---\n{out}")
            err = (done.stderr or "").strip()
            if err:
                state["output"].append(err)
            if done.returncode:
                state["error"] = err or f"{script} failed (exit {done.returncode}). See its output above."
                return
    finally:
        state["running"] = False
        PREPARE_LOCK.release()


def start_prepare(server, body) -> dict:
    """POST /api/prepare {\"clip_ids\": [\"PP-008\", ...]}: prepare clips in the background; poll GET for progress.
    A single {\"clip_id\": \"PP-008\"} from Clean works too."""
    try:
        request = json.loads(body)
    except ValueError:
        raise ApiError(400, "api.bad_json") from None
    if not isinstance(request, dict):
        raise ApiError(400, "api.bad_body")
    if "clip_id" in request:
        clips = [request["clip_id"]]
    else:
        clips = request.get("clip_ids")
    if not isinstance(clips, list) or not 1 <= len(clips) <= BULK_LIMIT \
            or not all(isinstance(c, str) and CLIP_ID.fullmatch(c) for c in clips):
        raise ApiError(400, "bulk.bad_ids", max=BULK_LIMIT)
    missing = next((c for c in clips if not (server.clips_dir / f"{c}.json").is_file()), None)
    if missing:
        raise ApiError(404, "api.no_clip", clip_id=missing, folder=display_path(server.clips_dir))
    if shutil.which("ffmpeg") is None:
        raise ApiError(422, "prepare.no_ffmpeg")
    if not PREPARE_LOCK.acquire(blocking=False):
        raise ApiError(409, "prepare.busy")
    PREPARE_STATE.update({"running": True, "clip_id": clips[0], "clips": clips, "stage": PREPARE_STEPS[0],
                          "current": 1, "output": [], "error": None})
    threading.Thread(target=prepare_worker, args=(clips, server), daemon=True).start()
    return {"started": True, "clips": clips}


def prepare_status(server, body) -> dict:
    """GET /api/prepare: progress and output of the current preparation."""
    return dict(PREPARE_STATE)


ROUTES = [
    ("GET", re.compile(r"/api/clips"), list_clips),
    ("POST", re.compile(r"/api/bulk"), bulk_links),
    ("POST", re.compile(r"/api/prepare"), start_prepare),
    ("GET", re.compile(r"/api/prepare"), prepare_status),
    ("GET", re.compile(r"/api/places/all"), list_places),
    ("POST", re.compile(r"/api/clips/([^/]+)/places/([0-9]{1,4})/place-id"), set_place_id),
    ("GET", re.compile(r"/api/clips/([^/]+)"), read_one),
    ("POST", re.compile(r"/api/clips/([^/]+)/places/([0-9]{1,4})"), save_one),
    ("POST", re.compile(r"/api/match"), run_match),
    ("GET", re.compile(r"/api/publish"), publish_summary),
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
                 places_dir: Path = PLACES_DIR, output: Path = FINAL_DATASET_FILE, audio_dir: Path = AUDIO_DIR,
                 answers_dir: Path = GEMINI_ANSWERS_DIR):
        self.clips_dir = Path(clips_dir).resolve()
        self.places_dir = Path(places_dir).resolve()
        self.static_dir = Path(static_dir).resolve()
        self.output_file = Path(output).resolve()
        self.audio_dir = Path(audio_dir).resolve()
        self.answers_dir = Path(answers_dir).resolve()
        self.areas = load_areas(areas_file)
        super().__init__((HOST, port), Handler)


def main():
    ap = argparse.ArgumentParser(description="The review page, on this computer only.")
    ap.add_argument("--port", type=int, default=DEFAULT_PORT)
    ap.add_argument("--clips-dir", type=Path, default=CLIPS_DIR)
    ap.add_argument("--places-dir", type=Path, default=PLACES_DIR)
    ap.add_argument("--areas", type=Path, default=AREAS_FILE)
    ap.add_argument("--output", type=Path, default=FINAL_DATASET_FILE, help="Website file written by Publish")
    args = ap.parse_args()
    if not args.clips_dir.is_dir():
        sys.exit(tr.text("app.no_clips_dir", folder=display_path(args.clips_dir)))
    try:
        server = ReviewServer(args.port, args.clips_dir, args.areas, places_dir=args.places_dir, output=args.output)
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
