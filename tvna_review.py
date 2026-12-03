"""What the team does by hand, with the same rules for the commands and the review page:
- 5b: save a person's review of one place in a clip file (only review fields; checked like stage5b_validate_clips.py);
- 5d: add, remove and order a place's photos (1 to 5).
Every message the team sees is in review/texts_en.json."""
import functools
import hashlib
import http.client
import json
import shutil
import tempfile
import threading
import urllib.error
import urllib.request
from pathlib import Path
from typing import List, Optional, Tuple

from stage5b_validate_clips import PLACEHOLDERS, check_place
from tvna_common import (
    BASE_DIR,
    CATEGORIES,
    IMAGE_MAX_BYTES,
    PLACE_ID,
    PLACES_DIR,
    USER_AGENT,
    cloudinary_keys,
    cloudinary_upload,
    display_path,
    load_json,
    make_jpg,
    match_district,
    norm,
    place_file,
    save_json,
    text_or_none,
)

TEXTS_FILE = BASE_DIR / "review" / "texts_en.json"
MAX_PHOTOS = 5
PHOTO_WIDTH = 1200
SOURCES = ["Google Maps", "Shop's own page", "Own photo"]
OTHER = "Other:"
PHOTO_FOLDER = "tvna/places"


class PhotoError(Exception):
    """The photo can't be added (or removed, moved). The message says why; the place file is not changed."""


@functools.lru_cache(maxsize=None)
def _texts() -> dict:
    return load_json(TEXTS_FILE)


def text(key: str, **values) -> str:
    return _texts()[key].format(**values)


def show(value) -> str:
    return json.dumps(value, ensure_ascii=False)


def photos_of(place: dict) -> list:
    """The place's photos; null, "" or a missing key = none yet. Anything else that is not a list is refused."""
    value = place.get("photos")
    if value in (None, ""):
        return []
    if not isinstance(value, list):
        raise PhotoError(text("check.not_list", value=show(value)))
    return value


def source_ok(source) -> bool:
    if not isinstance(source, str):
        return False
    if source.startswith(OTHER):
        return bool(source[len(OTHER):].strip())
    return source in SOURCES


def check_source(source) -> str:
    source = text_or_none(source)
    if not source_ok(source):
        raise PhotoError(text("photo.bad_source", sources=", ".join(SOURCES), source=show(source)))
    return source


def read_place(place_id: str, folder: Path) -> Tuple[Path, bytes, dict]:
    """(file, its bytes as read, the place). The bytes let a save refuse when someone changed the file meanwhile."""
    path = place_file(folder, place_id) if isinstance(place_id, str) and PLACE_ID.fullmatch(place_id) else None
    try:
        raw = path.read_bytes()
        place = json.loads(raw)
    except (AttributeError, OSError, ValueError):
        raise PhotoError(text("photo.no_place", place_id=show(place_id),
                              file=display_path(path) if path else "?")) from None
    if not isinstance(place, dict) or place.get("place_id") != place_id:
        raise PhotoError(text("photo.no_place", place_id=show(place_id), file=display_path(path)))
    return path, raw, place


_LOCKS: dict = {}
_LOCKS_GUARD = threading.Lock()


def file_lock(path: Path) -> threading.Lock:
    """One lock per file, so two saves at the same moment (the review page serves several people) can't both pass
    the "changed meanwhile" check and overwrite each other."""
    with _LOCKS_GUARD:
        return _LOCKS.setdefault(Path(path).resolve(), threading.Lock())


def save_place(path: Path, raw: bytes, place: dict) -> None:
    with file_lock(path):
        if path.read_bytes() != raw:
            raise PhotoError(text("photo.changed", file=display_path(path)))
        save_json(path, place)


def size_mb(n: int) -> str:
    return f"{n / 1024 / 1024:.1f}"


def get_image(image: str, dst: Path) -> None:
    """Copy a photo file, or download a photo link, into dst (20 MB at most)."""
    if image.startswith(("http://", "https://")):
        request = urllib.request.Request(image, headers={"User-Agent": USER_AGENT})
        try:
            with urllib.request.urlopen(request, timeout=30) as answer:
                if (answer.headers.get("Content-Type") or "").strip().lower().startswith("text/"):
                    raise PhotoError(text("photo.web_page"))
                data = answer.read(IMAGE_MAX_BYTES + 1)
                if len(data) > IMAGE_MAX_BYTES:
                    raise PhotoError(text("photo.too_big", size="over 20"))
                expected = answer.headers.get("Content-Length")
                if expected and expected.isdigit() and len(data) < int(expected):
                    raise PhotoError(text("photo.download_failed", reason="cut off, try again"))
        except urllib.error.HTTPError as e:
            raise PhotoError(text("photo.download_failed", reason=f"{e.code} {e.reason}")) from None
        except urllib.error.URLError as e:
            raise PhotoError(text("photo.download_failed", reason=f"no connection: {e.reason}")) from None
        except (OSError, ValueError, http.client.HTTPException) as e:
            raise PhotoError(text("photo.download_failed", reason=type(e).__name__)) from None
        dst.write_bytes(data)
        return
    src = Path(image).expanduser()
    if not src.is_file():
        raise PhotoError(text("photo.no_file", image=image))
    if src.stat().st_size > IMAGE_MAX_BYTES:
        raise PhotoError(text("photo.too_big", size=size_mb(src.stat().st_size)))
    shutil.copyfile(src, dst)


def add_photo(place_id: str, image: str, source: str, credit: str, folder: Path = PLACES_DIR) -> dict:
    """Check the photo, make it a 1200 px JPG (no EXIF), put it on Cloudinary and add {url, source, credit, sha256}
    to the place file. Returns the new entry. Raises PhotoError; then nothing is saved."""
    path, raw, place = read_place(place_id, folder)
    photos = photos_of(place)
    if len(photos) >= MAX_PHOTOS:
        raise PhotoError(text("photo.full", max=MAX_PHOTOS))
    source = check_source(source)
    credit = text_or_none(credit)
    if not credit:
        raise PhotoError(text("photo.no_credit"))
    keys = cloudinary_keys()
    if not keys:
        raise PhotoError(text("photo.no_keys"))
    with tempfile.TemporaryDirectory(prefix="tvna-") as tmp:
        original, jpg = Path(tmp) / "original", Path(tmp) / "photo.jpg"
        get_image(image, original)
        digest = hashlib.sha256(original.read_bytes()).hexdigest()
        for number, photo in enumerate(photos, 1):
            if isinstance(photo, dict) and photo.get("sha256") == digest:
                raise PhotoError(text("photo.duplicate", number=number))
        try:
            width, height = make_jpg(original, jpg, PHOTO_WIDTH)
        except ValueError as e:
            raise PhotoError(text("photo.unreadable", reason=str(e).removeprefix("can't read this picture (").removesuffix(")"))) from None
        try:
            url = cloudinary_upload(jpg, f"{PHOTO_FOLDER}/{place_id}-{digest[:10]}", keys)
        except ValueError as e:
            raise PhotoError(text("photo.upload_failed", reason=str(e))) from None
    entry = {"url": url, "source": source, "credit": credit, "sha256": digest}
    place["photos"] = photos + [entry]
    save_place(path, raw, place)
    return entry


def photo_at(photos: list, number) -> int:
    """The list index of photo number (1 = the first)."""
    if not isinstance(number, int) or isinstance(number, bool) or not 1 <= number <= len(photos):
        raise PhotoError(text("photo.bad_number", number=number, count=len(photos)))
    return number - 1


def peek_photo(place_id: str, number: int, folder: Path = PLACES_DIR) -> dict:
    """The photo before removing it, to ask the person first."""
    _, _, place = read_place(place_id, folder)
    photos = photos_of(place)
    photo = photos[photo_at(photos, number)]
    return photo if isinstance(photo, dict) else {"url": photo}


def remove_photo(place_id: str, number: int, folder: Path = PLACES_DIR) -> dict:
    """Take photo number off the place (e.g. a wrong photo just added). The picture stays on Cloudinary."""
    path, raw, place = read_place(place_id, folder)
    photos = photos_of(place)
    removed = photos.pop(photo_at(photos, number))
    place["photos"] = photos
    save_place(path, raw, place)
    return removed if isinstance(removed, dict) else {"url": removed}


def move_photo(place_id: str, number: int, to: int, folder: Path = PLACES_DIR) -> List[dict]:
    """Move photo number to position `to` (photo 1 is the main one on the website)."""
    path, raw, place = read_place(place_id, folder)
    photos = photos_of(place)
    photo = photos.pop(photo_at(photos, number))
    photos.insert(photo_at(photos + [None], to), photo)
    place["photos"] = photos
    save_place(path, raw, place)
    return photos


def photo_problems(place: dict) -> Tuple[Optional[int], List[str]]:
    """(number of photos or None when photos is not a list, problems) for the checker and the review page."""
    try:
        photos, problems = photos_of(place), []
    except PhotoError as e:
        return None, [str(e)]
    if len(photos) > MAX_PHOTOS:
        problems.append(text("check.too_many", count=len(photos), max=MAX_PHOTOS, place_id=place.get("place_id")))
    seen = {}
    for number, photo in enumerate(photos, 1):
        if not isinstance(photo, dict):
            problems.append(text("check.not_object", number=number, value=show(photo)))
            continue
        url = photo.get("url")
        if not isinstance(url, str) or not url.startswith("https://"):
            problems.append(text("check.bad_url", number=number, value=show(url)))
        if not source_ok(photo.get("source")):
            problems.append(text("check.bad_source", number=number, sources=", ".join(SOURCES),
                                 value=show(photo.get("source"))))
        if not text_or_none(photo.get("credit")):
            problems.append(text("check.no_credit", number=number))
        same = photo.get("sha256") or url
        if isinstance(same, str) and same in seen:
            problems.append(text("check.same_photo", number=number, other=seen[same]))
        elif isinstance(same, str):
            seen[same] = number
    return len(photos), problems


# --- 5b: a person's review of one place in a clip file ---

REVIEW_TEXT = ["place_name", "sub_category", "price_range", "area_description", "google_maps_url", "opening_hours",
               "speaker_opinion", "cleaned_by", "cleaner_note", "notes"]
REVIEW_LISTS = {"place_name_alt": [], "menu_items": None}  # the value saved when the list is empty (as the template)
PERSON_STATUSES = ["verified", "needs_review", "rejected"]  # auto_added is stage 4's label only
REVIEWERS = ["Titi", "Rak", "Reach"]  # the "Your name" list on the review page (cleaned_by)


class ReviewError(Exception):
    """The review can't be saved. The message says why; the clip file is not changed."""


class StaleVersion(ReviewError):
    """The clip file changed since the person opened it."""


def file_version(raw: bytes) -> str:
    """A short fingerprint of a file as it was read; a save with an older one is refused."""
    return hashlib.sha256(raw).hexdigest()[:16]


def clip_version(clip: dict) -> str:
    """The same fingerprint for a clip read from the database (its dict as sorted JSON)."""
    return file_version(json.dumps(clip, sort_keys=True, ensure_ascii=False).encode())


def read_clip(path: Path) -> Tuple[bytes, dict]:
    try:
        raw = Path(path).read_bytes()
        clip = json.loads(raw)
    except (OSError, ValueError) as e:
        raise ReviewError(text("review.cant_read", file=display_path(Path(path)), reason=e)) from None
    if not isinstance(clip, dict) or not isinstance(clip.get("fields"), list):
        raise ReviewError(text("review.no_fields", file=display_path(Path(path))))
    return raw, clip


def as_text_or_none(value) -> Optional[str]:
    """Trimmed text; "", spaces and placeholders such as "N/A" or "nothing" -> null (team rule)."""
    value = text_or_none(value)
    return None if value is None or value.lower() in PLACEHOLDERS else value


def clean_review_value(key: str, value, areas: List[dict]):
    """The value as it is saved: text trimmed, empty -> null, lists without blanks or repeats, choices checked."""
    if key in REVIEW_TEXT:
        if value is not None and not isinstance(value, str):
            raise ReviewError(text("review.not_text", field=key))
        return as_text_or_none(value)
    if key in REVIEW_LISTS:
        items = [] if value is None else value
        if not isinstance(items, list) or not all(isinstance(v, str) for v in items):
            raise ReviewError(text("review.not_list", field=key))
        kept = []
        for item in filter(None, map(as_text_or_none, items)):
            if norm(item) not in {norm(k) for k in kept}:
                kept.append(item)
        return kept or REVIEW_LISTS[key]
    choice = as_text_or_none(value) if isinstance(value, str) else value
    if key == "area":
        district = match_district(choice, areas) if isinstance(choice, str) else None
        if choice is not None and not district:
            raise ReviewError(text("review.bad_area", value=show(value)))
        return district
    if key == "category":
        if choice is not None and choice not in CATEGORIES:
            raise ReviewError(text("review.bad_category", value=show(value)))
        return choice
    if key == "verification_status":
        if choice not in PERSON_STATUSES:
            raise ReviewError(text("review.bad_status", value=show(value), statuses=", ".join(PERSON_STATUSES)))
        return choice
    raise ReviewError(text("review.not_editable", field=show(key)))


def save_review(path: Path, number: int, changes: dict, version: str, areas: List[dict]) -> dict:
    """Save a person's changes to place `number` (1 = the first) of a clip file. Refused when the file changed
    since `version`, when a value is not allowed, or when a verified place would have problems. A value sent back
    unchanged is kept as it is; a field not in `changes` is not touched, and one missing from the file counts as null. Saving the same values again writes nothing.
    Returns {"version", "place", "problems", "saved"}."""
    if not isinstance(changes, dict):
        raise ReviewError(text("review.bad_changes"))
    with file_lock(path):
        raw, clip = read_clip(path)
        if version != file_version(raw):
            raise StaleVersion(text("review.changed", file=display_path(Path(path))))
        places = clip["fields"]
        if not isinstance(number, int) or isinstance(number, bool) or not 1 <= number <= len(places) \
                or not isinstance(places[number - 1], dict):
            raise ReviewError(text("review.no_place", number=show(number), count=len(places)))
        place = places[number - 1]
        new = dict(place)
        for key, value in changes.items():
            if key not in REVIEW_TEXT and key not in REVIEW_LISTS and key not in ("area", "category", "verification_status"):
                raise ReviewError(text("review.not_editable", field=show(key)))
            if value == place.get(key):
                continue  # sent back unchanged: kept as it is, even a value the checks would refuse
            cleaned = clean_review_value(key, value, areas)
            if cleaned != place.get(key):
                new[key] = cleaned
        problems = check_place(new, areas)
        if new.get("verification_status") == "verified" and problems:
            key = "review.not_ready" if place.get("verification_status") != "verified" else "review.verified_problems"
            raise ReviewError(text(key, problems="; ".join(problems)))
        if new == place:
            return {"version": version, "place": place, "problems": problems, "saved": False}
        places[number - 1] = new
        save_json(path, clip)
        return {"version": file_version(Path(path).read_bytes()), "place": new, "problems": problems, "saved": True}
