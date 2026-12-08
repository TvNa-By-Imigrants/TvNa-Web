"""The rules a reviewed place must pass, shared by stage 5b and the review page."""
import difflib
import json
from typing import List
from urllib.parse import urlsplit

from tvna.common import CATEGORIES, as_list, category_list, has_maps_code, match_district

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
