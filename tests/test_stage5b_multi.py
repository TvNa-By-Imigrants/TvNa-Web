"""Offline checks for a clip with SEVERAL places to clean (the page's server, on fake stores): each place is saved on
its own (the others stay as they were), the clip version moves after every save, the list shows every place's group,
match gives each verified place its id (two mentions of one shop share one place; a rejected one is skipped), and the
place-id / new-place routes touch only the place asked for. No internet, data/ is never touched."""
import io
import json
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
import tvna.stages.stage5c_match_places as s5c  # noqa: E402
from fake_stores import FakeClipStore, FakeFinalStore, FakePlaceStore, connect  # noqa: E402

WORK = Path(tempfile.mkdtemp(prefix="tvna-test-"))
CLIPS, PLACES = FakeClipStore(), FakePlaceStore()
connect(CLIPS, PLACES, s5c)
DATA_BEFORE = {p: p.stat().st_mtime_ns for p in (PIPE / "data").rglob("*") if p.is_file()}
s5c.maps_key = lambda url: url  # a short link is never opened here; the same link = the same place

results = []
def check(name, cond, detail=""):
    results.append(bool(cond))
    print(("PASS " if cond else "FAIL ") + name + ("" if cond else f"\n     {detail}"))

def place(**over):
    p = json.loads((PIPE / "templates/tvna_clip_place_template.json").read_text(encoding="utf-8"))
    p.update(place_name="Shop", category="restaurant", speaker_opinion="Great.", completeness=0.67,
             missing_fields=["area"], verification_status="needs_review", flags=["name_from_caption"])
    p.update(over)
    return p

def clip_file(name, places):
    c = json.loads((PIPE / "templates/tvna_clip_template.json").read_text(encoding="utf-8"))
    c["clip_id"], c["fields"] = name, places
    CLIPS.save(c)

STATIC = WORK / "review"
STATIC.mkdir()
(STATIC / "index.html").write_text("<!doctype html><title>x</title>", encoding="utf-8")
LOG = io.StringIO()
sys.stderr = LOG
DATASET = WORK / "dataset.json"  # the repo's final_dataset.json is never read; "published" comes from the table
DATASET.write_text("[]", encoding="utf-8")
FINAL = FakeFinalStore()
server = app.ReviewServer(0, CLIPS, PLACES, PIPE / "data/reference/areas.json", static_dir=STATIC,
                          dataset_file=DATASET, final=FINAL)
threading.Thread(target=server.serve_forever, daemon=True).start()
BASE = f"http://127.0.0.1:{server.server_port}"

def call(path, body=None):
    data = None if body is None else json.dumps(body).encode()
    head = {"Content-Type": "application/json"} if data is not None else {}
    try:
        with urllib.request.urlopen(urllib.request.Request(BASE + path, data=data, headers=head), timeout=10) as r:
            return r.status, json.loads(r.read())
    except urllib.error.HTTPError as e:
        return e.code, json.loads(e.read())

def version(clip_id):
    return call(f"/api/clips/{clip_id}")[1]["version"]

def save(clip_id, number, changes, ver):
    return call(f"/api/clips/{clip_id}/places/{number}", {"version": ver, "changes": changes})

def verify(name):
    return {"verification_status": "verified", "area": "Chamkar Mon", "cleaned_by": "Dara", "google_maps_url": f"https://www.google.com/maps?cid={name}",
            "place_name": name}

# A clip with four places: Alpha (twice: two mentions of one shop), Beta, Gamma.
clip_file("PP-100", [place(place_name="Alpha"), place(place_name="Beta"), place(place_name="Gamma"),
                     place(place_name="Alpha")])

# ---------- read: every place is there, each with its own group ----------
status, ans = call("/api/clips/PP-100")
check("read: 4 places numbered 1..4, all still to review", status == 200
      and [p["number"] for p in ans["places"]] == [1, 2, 3, 4] and len(ans["clip"]["fields"]) == 4 and all(p["group"] in ("problems", "to_review") for p in ans["places"]), ans["places"])
status, ans = call("/api/clips")
mine = next(c for c in ans["clips"] if c["clip_id"] == "PP-100")
check("list: the clip shows all 4 places in order", [p["place_name"] for p in mine["places"]] == ["Alpha", "Beta", "Gamma", "Alpha"], mine)

# ---------- clean each place on its own ----------
v0 = version("PP-100")
status, ans = save("PP-100", 1, verify("Alpha"), v0)
after1 = CLIPS.get("PP-100")["fields"]
check("clean place 1: saved verified; places 2, 3, 4 untouched",
      status == 200 and ans["saved"] and after1[0]["verification_status"] == "verified"
      and [f["verification_status"] for f in after1[1:]] == ["needs_review"] * 3
      and [f["place_name"] for f in after1] == ["Alpha", "Beta", "Gamma", "Alpha"], (status, ans))
check("clean place 1: the clip's version moved", ans["version"] != v0 and ans["version"] == version("PP-100"), ans)
status, ans = save("PP-100", 2, verify("Beta"), v0)
check("clean place 2 with the version from before place 1 was saved: 409, nothing saved (the page reopens the clip)",
      status == 409 and "changed since you opened it" in ans["error"]
      and CLIPS.get("PP-100")["fields"][1]["verification_status"] == "needs_review", (status, ans))
v1 = version("PP-100")
status, ans = save("PP-100", 2, verify("Beta"), v1)
check("clean place 2 with the fresh version: saved", status == 200 and ans["saved"], (status, ans))
status, ans = save("PP-100", 3, {"verification_status": "rejected", "cleaner_note": "Closed"}, version("PP-100"))
check("clean place 3: rejected with a note", status == 200 and ans["saved"] and ans["group"] == "rejected", (status, ans))
status, ans = save("PP-100", 4, verify("Alpha"), version("PP-100"))
check("clean place 4: saved verified", status == 200 and ans["group"] == "ready", (status, ans))
status, ans = save("PP-100", 5, {"place_name": "x"}, version("PP-100"))
check("a place number past the last one: 400, nothing saved", status == 400 and "There is no place 5" in ans["error"], (status, ans))
status, ans = call("/api/clips")
mine = next(c for c in ans["clips"] if c["clip_id"] == "PP-100")
check("list: the groups are per place (ready, ready, rejected, ready)",
      [p["group"] for p in mine["places"]] == ["ready", "ready", "rejected", "ready"], mine["places"])
status, ans = call("/api/clips/PP-100")
check("read: each place's next step is null once it is ready or rejected",
      [p["to_fill"] for p in ans["places"]] == [None] * 4, ans["places"])

# ---------- match: every verified place gets an id; the rejected one is skipped ----------
before = CLIPS.snapshot()
status, ans = call("/api/match", {"clip_ids": ["PP-100"], "apply": False})
check("match preview: nothing saved", status == 200 and CLIPS.snapshot() == before and not PLACES.places, (status, ans))
status, ans = call("/api/match", {"clip_ids": ["PP-100"], "apply": True})
fields = CLIPS.get("PP-100")["fields"]
ids = [f["place_id"] for f in fields]
check("match apply: places 1, 2 and 4 have a real id; the rejected place 3 has none",
      status == 200 and all(app.PLACE_ID.fullmatch(ids[i] or "") for i in (0, 1, 3)) and ids[2] is None, ids)
check("match apply: the two mentions of Alpha (places 1 and 4) share one place; Beta has its own",
      ids[0] == ids[3] and ids[0] != ids[1] and len(PLACES.places) == 2, (ids, sorted(PLACES.places)))
check("match apply: Alpha and Beta are in the place store with their names",
      {PLACES.get(i)["place_name"] for i in set(ids) if i} == {"Alpha", "Beta"}, PLACES.snapshot())
once = CLIPS.snapshot()
status, ans = call("/api/match", {"clip_ids": ["PP-100"], "apply": True})
check("match again: nothing changes", status == 200 and CLIPS.snapshot() == once and len(PLACES.places) == 2, (status, ans))

# ---------- place-id and new-place touch only the place asked for ----------
clip_file("PP-101", [place(place_name="Delta", **{k: v for k, v in verify("Delta").items() if k != "place_name"}),
                     place(place_name="Echo", **{k: v for k, v in verify("Echo").items() if k != "place_name"})])
v = version("PP-101")
status, ans = call("/api/clips/PP-101/places/2/new-place", {"version": v})
f = CLIPS.get("PP-101")["fields"]
check("new place on place 2 only: place 2 has the new id, place 1 still has none",
      status == 200 and app.PLACE_ID.fullmatch(f[1]["place_id"] or "") and f[0]["place_id"] is None
      and PLACES.get(f[1]["place_id"])["place_name"] == "Echo", (status, ans, f))
status, ans = call("/api/clips/PP-101/places/1/new-place", {"version": v})
check("new place on place 1 with the old version (place 2 was saved meanwhile): 409",
      status == 409 and CLIPS.get("PP-101")["fields"][0]["place_id"] is None, (status, ans))
existing = next(iter(PLACES.places))
status, ans = call("/api/clips/PP-101/places/1/place-id", {"version": version("PP-101"), "place_id": existing})
f = CLIPS.get("PP-101")["fields"]
check("place-id on place 1 with the fresh version: saved; place 2 keeps its own id",
      status == 200 and f[0]["place_id"] == existing and f[1]["place_id"] != existing
      and app.PLACE_ID.fullmatch(f[1]["place_id"]), (status, ans, f))

# ---------- one place published, the other one is still there ----------
PHOTO = {"url": "https://res.cloudinary.com/x/a.jpg", "source": "Google Maps", "credit": "A", "sha256": "ab"}
PLACES.save({"place_id": "tvna_p_pub", "place_name": "Pub", "aliases": [], "area": "Chamkar Mon",
             "google_maps_url": None, "photos": [PHOTO]})
PLACES.save({"place_id": "tvna_p_wait", "place_name": "Wait", "aliases": [], "area": "Chamkar Mon",
             "google_maps_url": None, "photos": []})
clip_file("PP-102", [place(place_name="Pub", verification_status="verified", place_id="tvna_p_pub"),
                     place(place_name="Wait", verification_status="verified", place_id="tvna_p_wait")])
FINAL.set_mentions("tvna_p_pub", [{"clip_id": "PP-102"}])   # what a publish of the clip leaves in the table
status, ans = call("/api/clips")
mine = next(c for c in ans["clips"] if c["clip_id"] == "PP-102")
check("published place 1 is marked published; place 2 of the same clip is not, with no photo yet",
      [(p["published"], p["photo_count"]) for p in mine["places"]] == [(True, 1), (False, 0)], mine["places"])
clip_file("PP-103", [place(place_name="Pub", verification_status="verified", place_id="tvna_p_pub")])
status, ans = call("/api/clips")
new_clip = next(c for c in ans["clips"] if c["clip_id"] == "PP-103")
check("a new clip on an already-published place is not published until its own mention is in the table",
      [(p["published"], p["photo_count"]) for p in new_clip["places"]] == [(False, 1)], new_clip["places"])
check("place_published: true for any clip on a place with a row, false for a place with no row",
      [p["place_published"] for p in new_clip["places"]] == [True]
      and [p["place_published"] for p in mine["places"]] == [True, False], (new_clip["places"], mine["places"]))
for label, mentions in (("mentions null", None), ("mentions []", []), ("mention without clip_id", [{}]),
                        ("mention clip_id null", [{"clip_id": None}])):
    FINAL.set_mentions("tvna_p_pub", mentions)
    status, ans = call("/api/clips")
    got = next(c for c in ans["clips"] if c["clip_id"] == "PP-102")["places"][0]["published"]
    check(f"published row with {label}: not published, no crash", status == 200 and got is False, (status, got))
FINAL.set_mentions("tvna_p_pub", [{"clip_id": "PP-102"}])

status, ans = call("/api/clips/PP-102")
check("the clip still opens with both places after one is published", status == 200
      and [f["place_name"] for f in ans["clip"]["fields"]] == ["Pub", "Wait"], (status, ans))
status, ans = call("/api/places/tvna_p_wait/photos")
check("the waiting place can still be given photos (its photo page opens, 0 photos)",
      status == 200 and ans["count"] == 0, (status, ans))

# ---------- nothing else touched ----------
server.shutdown()
server.server_close()
sys.stderr = sys.__stderr__
check("data/ not touched", {p: p.stat().st_mtime_ns for p in (PIPE / "data").rglob("*") if p.is_file()} == DATA_BEFORE)
check("no internet used", not OUTSIDE, OUTSIDE)

print(f"\n{sum(results)}/{len(results)} passed")
sys.exit(0 if all(results) else 1)
