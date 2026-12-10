"""What the team does by hand, with the same rules for the commands and the review page:
- 5b: save a person's review of one place in a clip (only review fields; checked like stage5b_validate_clips.py);
- 6: a saved edit also updates the place record for the fields the website shares (sync_place);
- 5d: the photo rules (1 to 5 photos; the actions are in tvna/photos.py).
Every message the team sees is in tvna/web/static/texts_en.json."""
import functools
import hashlib
import http.client
import json
import shutil
import threading
import urllib.error
import urllib.request
from pathlib import Path
from typing import List, Optional, Tuple

from tvna.checks import PLACEHOLDERS, check_place
from tvna.matching import add_aliases
from tvna.common import (
    BASE_DIR,
    CATEGORIES,
    IMAGE_MAX_BYTES,
    USER_AGENT,
    category_list,
    load_json,
    match_district,
    name_key,
    norm,
    text_or_none,
)

TEXTS_FILE = BASE_DIR / "tvna" / "web" / "static" / "texts_en.json"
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


_LOCKS: dict = {}
_LOCKS_GUARD = threading.Lock()


def clip_lock(clip_id: str) -> threading.Lock:
    """One lock per clip, so two saves at the same moment (the review page serves several people) can't both pass
    the "changed meanwhile" check and overwrite each other."""
    with _LOCKS_GUARD:
        return _LOCKS.setdefault(clip_id, threading.Lock())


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


def photo_at(photos: list, number) -> int:
    """The list index of photo number (1 = the first)."""
    if not isinstance(number, int) or isinstance(number, bool) or not 1 <= number <= len(photos):
        raise PhotoError(text("photo.bad_number", number=number, count=len(photos)))
    return number - 1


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
        same = photo.get("sha256") or url
        if isinstance(same, str) and same in seen:
            problems.append(text("check.same_photo", number=number, other=seen[same]))
        elif isinstance(same, str):
            seen[same] = number
    return len(photos), problems


# --- 5b: a person's review of one place in a clip file ---

REVIEW_TEXT = ["place_name", "price_range", "area_description", "google_maps_url", "opening_hours",
               "speaker_opinion", "cleaned_by", "cleaner_note", "notes"]
REVIEW_LISTS = {"place_name_alt": [], "menu_items": None}  # the value saved when the list is empty (as the template)
PERSON_STATUSES = ["verified", "needs_review", "rejected"]  # auto_added is stage 4's label only
REVIEWERS = ["Titi", "Rak", "Reach"]  # the "Your name" list on the review page (cleaned_by)


class ReviewError(Exception):
    """The review can't be saved. The message says why; the clip is not changed."""


class StaleVersion(ReviewError):
    """The clip changed since the person opened it."""


def clip_version(clip: dict) -> str:
    """A short fingerprint of a clip's id and places (as sorted JSON); a save with an older one is refused. Only these,
    so a read without the transcript gives the same one."""
    seen = {"clip_id": clip.get("clip_id"), "fields": clip.get("fields")}
    return hashlib.sha256(json.dumps(seen, sort_keys=True, ensure_ascii=False).encode()).hexdigest()[:16]


def as_text_or_none(value) -> Optional[str]:
    """Trimmed text; "", spaces and placeholders such as "N/A" or "nothing" -> null (team rule)."""
    value = text_or_none(value)
    return None if value is None or value.lower() in PLACEHOLDERS else value


def clean_categories(value) -> Optional[List[str]]:
    """A category list from a list or one old text: blanks, placeholders and repeats dropped, each from CATEGORIES;
    empty -> null."""
    items = category_list(value)
    if not all(isinstance(v, str) for v in items):
        raise ReviewError(text("review.bad_category", value=show(value)))
    kept = list(dict.fromkeys(filter(None, map(as_text_or_none, items))))
    for item in kept:
        if item not in CATEGORIES:
            raise ReviewError(text("review.bad_category", value=show(item)))
    return kept or None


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
        return clean_categories(value)
    if key == "verification_status":
        if choice not in PERSON_STATUSES:
            raise ReviewError(text("review.bad_status", value=show(value), statuses=", ".join(PERSON_STATUSES)))
        return choice
    raise ReviewError(text("review.not_editable", field=show(key)))


def save_review(store, clip: dict, number: int, changes: dict, areas: List[dict]) -> dict:
    """Save a person's changes to place `number` (1 = the first) of `clip` in the store. The caller holds clip_lock
    and has checked the version. Refused when a value is not allowed or a verified place would have problems. A value
    sent back unchanged is kept as it is; a field not in `changes` is not touched, and one missing counts as null.
    Saving the same values again writes nothing. Returns {"version", "place", "problems", "saved"}."""
    if not isinstance(changes, dict):
        raise ReviewError(text("review.bad_changes"))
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
        return {"version": clip_version(clip), "place": place, "problems": problems, "saved": False}
    places[number - 1] = new
    store.save_fields(clip["clip_id"], {number - 1: {k: v for k, v in new.items() if v != place.get(k)}})
    return {"version": clip_version(clip), "place": new, "problems": problems, "saved": True}


# --- 6: the fields the website takes from the place record, not from the clip ---

def sync_place(server, place_id: str, place: dict) -> bool:
    """Copy place_name, google_maps_url and area from a saved clip place onto its place record, so an edit made in
    a published clip reaches the website (stage 6 reads them from the place). A changed name keeps the old one in
    aliases, so matching still works. Nothing is written when none of the three changed. Returns True when saved."""
    entry = server.places.get(place_id)
    if not isinstance(entry, dict):
        return False
    changed = False
    name, old = text_or_none(place.get("place_name")), text_or_none(entry.get("place_name"))
    if name and name != old:
        if old and name_key(old) != name_key(name):
            add_aliases(entry, [old])
        entry["place_name"] = name
        changed = True
    for key in ("google_maps_url", "area"):
        value = text_or_none(place.get(key))
        if value != entry.get(key):
            entry[key] = value
            changed = True
    if changed:
        server.places.save(entry)
    return changed
