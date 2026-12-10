"""Offline checks for the review page's "Match my clips" routes (POST /api/match and
POST /api/clips/PP-NNN/places/N/place-id): a preview saves nothing, apply saves and is safe to run twice, the
list of clip ids picks the clips, only one match runs at a time, unclear places carry suggestions, and every bad input to the
place-id route is refused. No internet (a socket guard), and data/ is never touched."""
import io
import json
import os
import socket
import sys
import tempfile
import threading
import urllib.error
import urllib.request
from pathlib import Path

PIPE = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(PIPE))
sys.path.insert(0, str(PIPE / "tests"))

OUTSIDE = []
real_connect = socket.socket.connect
def local_only(self, address):
    if isinstance(address, tuple) and address[0] not in ("127.0.0.1", "::1", "localhost"):
        OUTSIDE.append(address)
        raise OSError("test: no internet")
    return real_connect(self, address)
socket.socket.connect = local_only

import tvna.web.app as app  # noqa: E402
from tvna import matching  # noqa: E402
from fake_stores import FakeClipStore, FakeFinalStore, FakePlaceStore, connect  # noqa: E402
from tvna.common import load_areas  # noqa: E402

WORK = Path(tempfile.mkdtemp(prefix="tvna-test-"))
STATIC = WORK / "review"
CLIPS, PLACES = FakeClipStore(), FakePlaceStore()
connect(CLIPS, PLACES, matching)
AREAS = load_areas(PIPE / "data/reference/areas.json")
DATA_BEFORE = {p: p.stat().st_mtime_ns for p in (PIPE / "data").rglob("*") if p.is_file()}

results = []
def check(name, cond, detail=""):
    results.append(bool(cond))
    print(("PASS " if cond else "FAIL ") + name + ("" if cond else f"\n     {detail}"))


def place(**over):
    p = json.loads((PIPE / "templates/tvna_clip_place_template.json").read_text(encoding="utf-8"))
    p.update(place_id=None, place_name=None, place_name_alt=[], area=None, google_maps_url=None,
             verification_status="verified")
    p.update(over)
    return p


def clip_file(name, places):
    c = json.loads((PIPE / "templates/tvna_clip_template.json").read_text(encoding="utf-8"))
    c["clip_id"] = name
    c["fields"] = places
    CLIPS.save(c)


def place_entry(place_id, name, aliases=(), maps=None, area="Chamkar Mon", photos=None):
    entry = {"place_id": place_id, "place_name": name, "aliases": list(aliases), "area": area,
             "google_maps_url": maps, "photos": photos if photos is not None else []}
    PLACES.save(entry)


# Two existing places: one to match by alias, one to suggest for an unclear name.
place_entry("tvna_p_0001", "Hanjang Coffee & Eatery", ["Hanjang Coffee & Eatery", "Hanjan"])
place_entry("tvna_p_0002", "Sunrise Coffee House B")

# PP-002: a brand-new place (no match). PP-003: matches tvna_p_0001 by its alias "Hanjan".
clip_file("PP-002", [place(place_name="Totally Unique Place XYZ")])
clip_file("PP-003", [place(place_name="Hanjan")])
# PP-004: "...House A" vs existing "...House B" = 94%: unclear, suggests tvna_p_0002. Plus a not-verified place.
clip_file("PP-004", [place(place_name="Sunrise Coffee House A"),
                     place(place_name="Not Checked Yet", verification_status="needs_review")])
# PP-010: outside a 2..5 range (range test). A verified new place.
clip_file("PP-010", [place(place_name="Far Away Shop")])

STATIC.mkdir()
(STATIC / "index.html").write_text("<!doctype html><title>TvNa review</title>", encoding="utf-8")

LOG = io.StringIO()
sys.stderr = LOG
server = app.ReviewServer(0, CLIPS, PLACES, PIPE / "data/reference/areas.json", static_dir=STATIC,
                          final=FakeFinalStore())
PORT = server.server_port
threading.Thread(target=server.serve_forever, daemon=True).start()
BASE = f"http://127.0.0.1:{PORT}"
SEEN = []


def call(path, body=None, headers=None, raw=None, method=None):
    data = raw if raw is not None else (None if body is None else json.dumps(body).encode())
    head = {"Content-Type": "application/json"} if data is not None else {}
    head.update(headers or {})
    request = urllib.request.Request(BASE + path, data=data, headers=head, method=method)
    try:
        with urllib.request.urlopen(request, timeout=10) as r:
            status, content = r.status, r.read()
    except urllib.error.HTTPError as e:
        status, content = e.code, e.read()
    SEEN.append(content.decode("utf-8", "replace"))
    try:
        return status, json.loads(content)
    except ValueError:
        return status, content


def snapshot():
    return CLIPS.snapshot(), PLACES.snapshot()


def clip_place_id(name, number=1):
    return CLIPS.get(name)["fields"][number - 1].get("place_id")


# ---------- POST /api/match: preview ----------
before = snapshot()
status, data = call("/api/match", {"clip_ids": None, "apply": False})
check("preview: 200 and applied false", status == 200 and data.get("applied") is False, (status, data))
groups = data.get("groups", {})
check("preview: new place listed under new", any("Totally Unique" in e["text"] for e in groups.get("new", [])), groups.get("new"))
check("preview: Hanjan matched to tvna_p_0001",
      any(e.get("place_id") == "tvna_p_0001" for e in groups.get("matched", [])), groups.get("matched"))
unclear = groups.get("unclear", [])
check("preview: Sunrise A is unclear with a suggestion tvna_p_0002",
      any(e["place_name"] == "Sunrise Coffee House A"
          and any(s["place_id"] == "tvna_p_0002" for s in e.get("suggestions", [])) for e in unclear), unclear)
check("preview: suggestion carries place details (name, photos count)",
      all(isinstance(s.get("place_name"), str) and (s.get("photos") is None or isinstance(s["photos"], int))
          for e in unclear for s in e.get("suggestions", [])), unclear)
check("preview: the not-verified place waits",
      any("Not Checked Yet" in e["text"] for e in groups.get("waiting", [])), groups.get("waiting"))
check("preview: saved nothing in the stores", snapshot() == before, "stores changed during preview")
check("preview: no place_id written to the clip", clip_place_id("PP-002") is None, clip_place_id("PP-002"))

# ---------- clip_ids ----------
status, data = call("/api/match", {"clip_ids": ["PP-002", "PP-003", "PP-004"], "apply": False})
texts = [e["text"] for v in data["groups"].values() for e in v]
check("clip_ids: PP-010 (Far Away Shop) is left out",
      not any("Far Away Shop" in tx for tx in texts) and any("Totally Unique" in tx for tx in texts), texts)
status, data = call("/api/match", {"clip_ids": [], "apply": False})
texts = [e["text"] for v in data["groups"].values() for e in v]
check("clip_ids []: every clip", any("Far Away Shop" in tx for tx in texts), texts)
clip_file("PP-020", [place(place_name="Copy Shop")])
dup = CLIPS.get("PP-020")
dup["duplicate_of"] = "PP-002"
CLIPS.save(dup)
status, data = call("/api/match", {"clip_ids": ["PP-020", "PP-002", "PP-002"], "apply": False})
texts = [e["text"] for v in data["groups"].values() for e in v]
check("clip_ids: a duplicate_of clip is skipped, a repeated id counts once",
      status == 200 and not any("Copy Shop" in tx for tx in texts)
      and sum("Totally Unique" in tx for tx in texts) == 1, (status, texts))
status, data = call("/api/match", {"apply": False})
check("no clip_ids key = every clip", status == 200 and any("Far Away Shop" in e["text"] for v in data["groups"].values() for e in v), status)
before_bad = snapshot()
for bad, why in [(["PP-002", "PP-404"], "an id that is not in the database"), (["PP-002", "nope"], "not a clip id"),
                 (["PP-002", 5], "a number"), ("PP-002", "a text, not a list"), ({"a": 1}, "an object"), (7, "a number")]:
    status, data = call("/api/match", {"clip_ids": bad, "apply": True})
    check(f"clip_ids {why}: 400, nothing changed", status == 400 and "clip_ids" in data.get("error", "")
          and snapshot() == before_bad, (status, data))
status, data = call("/api/match", {"from": 2, "to": 5, "apply": False})
check("the old from/to is ignored (every clip)", status == 200 and any("Far Away Shop" in e["text"] for v in data["groups"].values() for e in v), status)

# ---------- apply (PP-002..PP-004 only, so PP-010 stays free for the place-id tests below) ----------
status, data = call("/api/match", {"clip_ids": ["PP-002", "PP-003", "PP-004"], "apply": True})
check("apply: 200 and applied true", status == 200 and data.get("applied") is True, (status, data))
new_id = clip_place_id("PP-002")  # PP-002 is a brand-new place; its id is a fresh uuid
check("apply: a new place file is created for PP-002 (fresh id, not an existing one)",
      bool(app.PLACE_ID.fullmatch(new_id or "")) and new_id not in {"tvna_p_0001", "tvna_p_0002"}
      and PLACES.get(new_id) is not None, new_id)
check("apply: PP-002 now has a real place_id", bool(app.PLACE_ID.fullmatch(clip_place_id("PP-002") or "")),
      clip_place_id("PP-002"))
check("apply: PP-003 Hanjan now has tvna_p_0001", clip_place_id("PP-003") == "tvna_p_0001", clip_place_id("PP-003"))
check("apply: unclear Sunrise A still has no id", clip_place_id("PP-004") is None, clip_place_id("PP-004"))

# ---------- /api/clips carries place_id (the Match to-do list needs it) ----------
status, data = call("/api/clips")
listed = {c["clip_id"]: c for c in data.get("clips", [])}
check("list: a matched place shows its place_id, an unmatched one shows null",
      listed.get("PP-002", {}).get("places", [{}])[0].get("place_id") == new_id
      and listed.get("PP-004", {}).get("places", [{}])[0].get("place_id") is None, listed.get("PP-002"))

# ---------- apply again: nothing changes ----------
after_apply = snapshot()
status, data = call("/api/match", {"clip_ids": ["PP-002", "PP-003", "PP-004"], "apply": True})
check("apply again: nothing changed (safe to run twice)", snapshot() == after_apply, "stores changed on the 2nd apply")
check("apply again: no new place", len(PLACES.places) == 3, sorted(PLACES.places))

# ---------- busy lock ----------
app.MATCH_LOCK.acquire()
try:
    status, data = call("/api/match", {"apply": False})
    check("busy: a second match gets 409", status == 409 and "already running" in data.get("error", ""), (status, data))
finally:
    app.MATCH_LOCK.release()
status, data = call("/api/match", {"apply": False})
check("busy: lock released, match works again", status == 200, (status, data))

# ---------- POST place-id: happy paths ----------
def version(name):
    return call(f"/api/clips/{name}")[1]["version"]


status, data = call("/api/clips/PP-004/places/1/place-id", {"version": version("PP-004"), "place_id": "tvna_p_0002"})
check("place-id: unclear place takes the suggested id", status == 200 and data.get("saved") is True
      and clip_place_id("PP-004") == "tvna_p_0002", (status, data))
# PP-002 already has a real id now -> refused.
status, data = call("/api/clips/PP-002/places/1/place-id", {"version": version("PP-002"), "place_id": "tvna_p_0001"})
check("place-id: a place that already has an id is refused (400)", status == 400 and "already" in data.get("error", ""), (status, data))

# Give PP-010 "new" by hand (it is verified, no id yet).
status, data = call("/api/clips/PP-010/places/1/place-id", {"version": version("PP-010"), "place_id": "new"})
check("place-id: can write \"new\"", status == 200 and clip_place_id("PP-010") == "new", (status, data))

# ---------- POST place-id: bad inputs ----------
status, data = call("/api/clips/PP-010/places/1/place-id", {"version": version("PP-010"), "place_id": "tvna_p_9999"})
check("place-id: unknown id (no file) refused (404)", status == 404 and "no place" in data.get("error", "").lower(), (status, data))
# The not-verified place (PP-004 place 2).
status, data = call("/api/clips/PP-004/places/2/place-id", {"version": version("PP-004"), "place_id": "tvna_p_0001"})
check("place-id: a not-verified place is refused (400)", status == 400 and "verified" in data.get("error", ""), (status, data))
status, data = call("/api/clips/PP-004/places/1/place-id", {"version": "stale000", "place_id": "tvna_p_0002"})
check("place-id: a stale version is refused (409)", status == 409, (status, data))
status, data = call("/api/clips/PP-004/places/1/place-id", {"version": version("PP-004"), "place_id": ""})
check("place-id: \"\" is not an id (400)", status == 400, (status, data))
status, data = call("/api/clips/PP-004/places/1/place-id", {"version": version("PP-004"), "place_id": None})
check("place-id: null is not an id (400)", status == 400, (status, data))
status, data = call("/api/clips/PP-004/places/1/place-id", {"version": version("PP-004")})
check("place-id: missing place_id key (400)", status == 400, (status, data))
status, data = call("/api/clips/PP-004/places/1/place-id", {"place_id": "tvna_p_0002"})
check("place-id: missing version (400)", status == 400, (status, data))
status, data = call("/api/clips/PP-999/places/1/place-id", {"version": "x", "place_id": "new"})
check("place-id: unknown clip (404)", status == 404, (status, data))

# ---------- apply writes only the place_id: the transcript and the other columns stay as they were ----------
clip_file("PP-011", [place(place_name="Light Read Cafe", cleaner_note="keep me")])
stored = CLIPS.get("PP-011")
stored["stt"]["transcript"], stored["source"]["caption"] = "a long transcript", "a caption"
CLIPS.save(stored)
status, data = call("/api/match", {"clip_ids": ["PP-011"], "apply": True})
now = CLIPS.get("PP-011")
new_id = now["fields"][0]["place_id"]
now["fields"][0]["place_id"] = None
check("apply from the light read: the place gets its id and nothing else in the clip changes",
      status == 200 and bool(app.PLACE_ID.fullmatch(new_id or "")) and now == stored, (status, new_id))

# ---------- method / not-local guards reuse the shared handler ----------
status, data = call("/api/match", method="GET")
check("match: GET not allowed (405)", status == 405, (status, data))
status, data = call("/api/match", {"apply": False}, headers={"Host": "evil.example"})
check("match: another Host refused (403)", status == 403, (status, data))

# ---------- nothing in the repo's data/ changed ----------
after = {p: p.stat().st_mtime_ns for p in (PIPE / "data").rglob("*") if p.is_file()}
check("data/ never touched", after == DATA_BEFORE, "the repo's data/ changed")
check("no internet used", not OUTSIDE, OUTSIDE)
leaked = [line for line in SEEN if "fake-secret" in line or "/Users/" in line]
check("no secret or home path leaked in any response", not leaked, leaked[:1])

passed = sum(results)
print(f"\n{passed}/{len(results)} passed")
sys.exit(0 if passed == len(results) else 1)
