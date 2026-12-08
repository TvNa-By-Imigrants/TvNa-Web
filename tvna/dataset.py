"""Build the website's records from clips and places: stage 6 publishes them, the review page previews them."""
import json
from typing import Optional

from tvna.common import is_rejected, is_verified, match_districts, norm, text_or_none
from tvna.review import photo_problems, photos_of

LIST_FIELDS = ["category", "price_range", "area", "area_description", "opening_hours", "menu_items"]
CHECK_FIELDS = ["price_range", "opening_hours"]  # not category: a place can have several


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
                "See: python -m tvna.stages.stage5d_check_photos")
    if not count:
        return (f"{who}: no photo yet, so not published. Add 1 to 5: python -m tvna.stages.stage5d_add_photo {place_id} "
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


def build_records(clips, places, areas):
    """Join the clips to the places: (records, warnings, no_photo). Writes nothing, so the review page can show
    what stage 6 would publish. `records` is sorted by place_id; `no_photo` holds the place_ids left out for photos."""
    records, warnings = {}, []
    no_place_id, no_photo = 0, set()

    def warn(text):
        if text not in warnings:
            warnings.append(text)

    for clip in clips:
        clip_id = name = clip["clip_id"]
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
                warn(f"{label}: {place_id} has no place in the database, so not published. Run stage 5c")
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
            warnings.append(f"{rec['place_id']}: no place_name, so the website shows no name")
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

    return sorted(records.values(), key=lambda r: r["place_id"]), warnings, no_photo
