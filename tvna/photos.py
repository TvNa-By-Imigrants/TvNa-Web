"""5d photo actions on a place in the dev database (PlaceStore): same rules and messages as the file-based
helpers in tvna/review.py (the review app still uses those until step 10, then they go)."""
import hashlib
import tempfile
from pathlib import Path
from typing import List

from tvna.common import PLACE_ID, cloudinary_keys, cloudinary_upload, make_jpg, text_or_none
from tvna.review import (
    MAX_PHOTOS,
    PHOTO_FOLDER,
    PHOTO_WIDTH,
    PhotoError,
    check_source,
    get_image,
    photo_at,
    photos_of,
    show,
    text,
)


def get_place(store, place_id: str) -> dict:
    """The place from the store; a wrong id or a place that is not there raises PhotoError."""
    place = store.get(place_id) if isinstance(place_id, str) and PLACE_ID.fullmatch(place_id) else None
    if place is None:
        raise PhotoError(text("photo.no_place_db", place_id=show(place_id)))
    return place


def save_photos(store, place: dict, photos: list) -> None:
    """Save the new photo list, unless someone else changed this place's photos since it was read."""
    fresh = store.get(place["place_id"])
    if fresh is None or photos_of(fresh) != photos_of(place):
        raise PhotoError(text("photo.changed_db", place_id=place["place_id"]))
    store.save({**place, "photos": photos})


def add_photo(store, place_id: str, image: str, source: str, credit: str) -> dict:
    """Check the photo, make it a 1200 px JPG (no EXIF), put it on Cloudinary and add {url, source, credit, sha256}
    to the place. Returns the new entry. Raises PhotoError; then nothing is saved."""
    place = get_place(store, place_id)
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
            make_jpg(original, jpg, PHOTO_WIDTH)
        except ValueError as e:
            raise PhotoError(text("photo.unreadable", reason=str(e).removeprefix("can't read this picture (").removesuffix(")"))) from None
        try:
            url = cloudinary_upload(jpg, f"{PHOTO_FOLDER}/{place_id}-{digest[:10]}", keys)
        except ValueError as e:
            raise PhotoError(text("photo.upload_failed", reason=str(e))) from None
    entry = {"url": url, "source": source, "credit": credit, "sha256": digest}
    save_photos(store, place, photos + [entry])
    return entry


def peek_photo(store, place_id: str, number: int) -> dict:
    """The photo before removing it, to ask the person first."""
    photos = photos_of(get_place(store, place_id))
    photo = photos[photo_at(photos, number)]
    return photo if isinstance(photo, dict) else {"url": photo}


def remove_photo(store, place_id: str, number: int) -> dict:
    """Take photo number off the place (e.g. a wrong photo just added). The picture stays on Cloudinary."""
    place = get_place(store, place_id)
    photos = list(photos_of(place))
    removed = photos.pop(photo_at(photos, number))
    save_photos(store, place, photos)
    return removed if isinstance(removed, dict) else {"url": removed}


def move_photo(store, place_id: str, number: int, to: int) -> List[dict]:
    """Move photo number to position `to` (photo 1 is the main one on the website)."""
    place = get_place(store, place_id)
    photos = list(photos_of(place))
    photo = photos.pop(photo_at(photos, number))
    photos.insert(photo_at(photos + [None], to), photo)
    save_photos(store, place, photos)
    return photos
