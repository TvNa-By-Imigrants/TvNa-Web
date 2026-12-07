"""Offline checks for the Compare routes in tvna/web/app.py (the Publish step): GET /api/places/<id>/compare reads a
published place's row beside what a clip's matched field says, with every good and bad input. No database and no
network beyond 127.0.0.1: fake stores and an in-memory FakeFinalStore."""
import json
import sys
import threading
import urllib.error
import urllib.request
from pathlib import Path

PIPE = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(PIPE))
sys.path.insert(0, str(PIPE / "tests"))

import tvna.web.app as app  # noqa: E402
import tvna.stages.stage5c_match_places as s5c  # noqa: E402
from fake_stores import FakeClipStore, FakeFinalStore, FakePlaceStore, connect  # noqa: E402

CLIPS, PLACES, FINAL = FakeClipStore(), FakePlaceStore(), FakeFinalStore()
connect(CLIPS, PLACES, s5c)

results = []


def check(name, cond, detail=""):
    results.append(bool(cond))
    print(("PASS " if cond else "FAIL ") + name + ("" if cond else f"\n     {detail}"))


def field(**over):
    p = json.loads((PIPE / "templates/tvna_clip_place_template.json").read_text(encoding="utf-8"))
    p.update(place_name="Hanjan Coffee", category=["cafe", "bar"], price_range="$5", area="Chamkar Mon",
             area_description="near river", google_maps_url="https://maps.app.goo.gl/x", opening_hours="9am-5pm",
             menu_items=["coffee", "tea"], speaker_opinion="Great.", verification_status="verified",
             place_id="tvna_p_x")
    p.update(over)
    return p


def clip(clip_id, fields):
    c = json.loads((PIPE / "templates/tvna_clip_template.json").read_text(encoding="utf-8"))
    c["clip_id"], c["fields"] = clip_id, fields
    c["source"]["caption"] = "caption"
    CLIPS.save(c)


clip("PP-100", [field()])
clip("PP-101", [field(verification_status="needs_review")])          # not verified
clip("PP-102", [field(place_id="tvna_p_other")])                     # matched elsewhere
clip("PP-103", None)                                                 # stage 4 not run

FINAL.replace([{
    "place_id": "tvna_p_x", "place_name": "Hanjan Coffee", "area": "Chamkar Mon",
    "google_maps_url": "https://maps.app.goo.gl/x", "popularity": 1,
    "category": ["cafe"], "price_range": ["$3"], "area_description": ["near river"],
    "opening_hours": ["8am-4pm"], "menu_items": ["coffee"],
    "photos": [{"url": "https://c/1.jpg", "source": "Google Maps", "credit": "Dara"}],
    "mentions": [{"clip_id": "PP-100", "speaker_opinion": "Good"}]}])

server = app.ReviewServer(0, CLIPS, PLACES, PIPE / "data/reference/areas.json",
                          static_dir=PIPE / "tvna/web/static", final=FINAL)
PORT = server.server_port
threading.Thread(target=server.serve_forever, daemon=True).start()
BASE = f"http://127.0.0.1:{PORT}"


def get(path):
    request = urllib.request.Request(BASE + path, method="GET")
    try:
        with urllib.request.urlopen(request, timeout=10) as r:
            return r.status, json.loads(r.read())
    except urllib.error.HTTPError as e:
        return e.code, json.loads(e.read())


def post(path, body):
    data = json.dumps(body).encode()
    request = urllib.request.Request(BASE + path, data=data, method="POST",
                                     headers={"Content-Type": "application/json"})
    try:
        with urllib.request.urlopen(request, timeout=10) as r:
            return r.status, json.loads(r.read())
    except urllib.error.HTTPError as e:
        return e.code, json.loads(e.read())


MAPS_FULL = ("https://www.google.com/maps/place/Hanjan/@11.5,104.9,17z/data=!3m1!4b1!4m6!3m5"
             "!1s0x310951234567890a:0xabcdef1234567890!8m2!3d11.5!4d104.9")


def full_fields(**over):
    f = {"place_name": "Hanjan Coffee", "area": "Chamkar Mon", "google_maps_url": MAPS_FULL,
         "category": ["cafe"], "price_range": ["$3"], "area_description": ["near river"],
         "opening_hours": ["8am-4pm"], "menu_items": ["coffee"]}
    f.update(over)
    return f


def cur_pa():
    """The row's current published_at (the version guard), read fresh before a save."""
    return get("/api/places/tvna_p_x/compare?clip=PP-100&n=1")[1]["published"]["published_at"]


# 1. a good compare
status, ans = get("/api/places/tvna_p_x/compare?clip=PP-100&n=1")
check("1 ok: 200", status == 200, ans)
check("1 published row carries the 8 team fields plus popularity, photos, mentions and published_at",
      ans["published"]["place_name"] == "Hanjan Coffee" and ans["published"]["category"] == ["cafe"]
      and ans["published"]["popularity"] == 1 and len(ans["published"]["photos"]) == 1
      and len(ans["published"]["mentions"]) == 1 and "published_at" in ans["published"], ans["published"])
check("1 clip side: scalars as text, every list field a deduped list",
      ans["clip"] == {"place_name": "Hanjan Coffee", "area": "Chamkar Mon",
                      "google_maps_url": "https://maps.app.goo.gl/x", "category": ["cafe", "bar"],
                      "price_range": ["$5"], "area_description": ["near river"], "opening_hours": ["9am-5pm"],
                      "menu_items": ["coffee", "tea"]}, ans["clip"])
check("1 new: scalar only when it differs; each list the items not published yet",
      ans["new"] == {"place_name": None, "area": None, "google_maps_url": None, "category": ["bar"],
                     "price_range": ["$5"], "area_description": [], "opening_hours": ["9am-5pm"],
                     "menu_items": ["tea"]}, ans["new"])

# 2. the place has no published row yet -> 404, clear key (not a crash)
PLACES.save({"place_id": "tvna_p_norow", "place_name": "No Row", "aliases": [], "photos": []})
clip("PP-200", [field(place_id="tvna_p_norow")])
status, ans = get("/api/places/tvna_p_norow/compare?clip=PP-200&n=1")
check("2 no published row -> 404 compare_no_row", status == 404 and "published" in ans["error"].lower(), (status, ans))

# 3. bad inputs
status, ans = get("/api/places/not-an-id/compare?clip=PP-100&n=1")
check("3 bad place id -> 404", status == 404, (status, ans))
for label, q in (("no clip", "n=1"), ("bad clip", "clip=nope&n=1"), ("no n", "clip=PP-100"),
                 ("n not a number", "clip=PP-100&n=x")):
    status, ans = get(f"/api/places/tvna_p_x/compare?{q}")
    check(f"3 {label} -> 400 bad_compare or 404", status in (400, 404), (label, status, ans))
status, ans = get("/api/places/tvna_p_x/compare?clip=PP-100&n=2")
check("3 field number out of range -> 404", status == 404, (status, ans))

# 4. the field must be verified and matched to this exact place
status, ans = get("/api/places/tvna_p_x/compare?clip=PP-101&n=1")
check("4 field not verified -> 400", status == 400, (status, ans))
status, ans = get("/api/places/tvna_p_x/compare?clip=PP-102&n=1")
check("4 field matched to another place -> 400 compare_wrong_place", status == 400, (status, ans))
status, ans = get("/api/places/tvna_p_x/compare?clip=PP-103&n=1")
check("4 stage 4 not run on the clip -> 422", status == 422, (status, ans))
status, ans = get("/api/places/tvna_p_x/compare?clip=PP-999&n=1")
check("4 no such clip -> 404", status == 404, (status, ans))

# 5. POST save ok: change a scalar, add and remove list items; version-guarded
pa = cur_pa()
status, ans = post("/api/places/tvna_p_x/compare",
                   {"published_at": pa, "fields": full_fields(place_name="Hanjan Cafe",
                                                              category=["cafe", "bar"], menu_items=["tea"])})
check("5 ok: 200 and saved", status == 200 and ans["saved"] is True, (status, ans))
check("5 scalar changed, item added, item removed, published_at bumped",
      ans["published"]["place_name"] == "Hanjan Cafe" and ans["published"]["category"] == ["cafe", "bar"]
      and ans["published"]["menu_items"] == ["tea"] and ans["published"]["published_at"] != pa, ans["published"])
check("5 popularity, photos and mentions left untouched",
      ans["published"]["popularity"] == 1 and len(ans["published"]["photos"]) == 1
      and len(ans["published"]["mentions"]) == 1, ans["published"])

# 6. the same (now old) published_at is stale
status, ans = post("/api/places/tvna_p_x/compare", {"published_at": pa, "fields": full_fields()})
check("6 stale published_at -> 409", status == 409, (status, ans))

# 7. validation, all before the version guard (so a fixed published_at is fine)
good = cur_pa()
for label, fields in (("bad area", full_fields(area="BKK1")),
                      ("bad category", full_fields(category=["spaceship"])),
                      ("share link, no place code", full_fields(google_maps_url="https://maps.app.goo.gl/abc")),
                      ("maps link with no code", full_fields(google_maps_url="https://www.google.com/maps/place/x/@1,2,15z")),
                      ("list field not a list", full_fields(price_range="$5"))):
    status, ans = post("/api/places/tvna_p_x/compare", {"published_at": good, "fields": fields})
    check(f"7 {label} -> 400", status == 400, (label, status, ans))
check("7 missing fields key -> 400",
      post("/api/places/tvna_p_x/compare", {"published_at": good})[0] == 400)
check("7 missing published_at -> 400",
      post("/api/places/tvna_p_x/compare", {"fields": full_fields()})[0] == 400)
check("7 bad place id -> 404",
      post("/api/places/not-an-id/compare", {"published_at": "1", "fields": full_fields()})[0] == 404)
check("7 valid fields but the place has no row -> 404 compare_no_row",
      post("/api/places/tvna_p_norow/compare", {"published_at": "1", "fields": full_fields()})[0] == 404)

# 8. a field filled / null / "" / missing: "" -> null, missing list -> []
for label, fields, col, want in (
        ("place_name filled", full_fields(place_name="New Name"), "place_name", "New Name"),
        ('place_name ""', full_fields(place_name=""), "place_name", None),
        ("area null", full_fields(area=None), "area", None),
        ("category []", full_fields(category=[]), "category", []),
        ("menu_items missing key", {k: v for k, v in full_fields().items() if k != "menu_items"}, "menu_items", [])):
    status, ans = post("/api/places/tvna_p_x/compare", {"published_at": cur_pa(), "fields": fields})
    check(f"8 {label} -> {want!r}", status == 200 and ans["published"][col] == want, (label, status, ans))

print(f"\n{sum(results)}/{len(results)} passed")
server.server_close()
sys.exit(0 if all(results) else 1)
