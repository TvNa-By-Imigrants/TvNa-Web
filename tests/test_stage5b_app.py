"""Offline checks for the review page's server (tvna/web/app.py): every route with good and bad input, only this
computer, size and JSON limits, 409 on a stale version, saving twice changes nothing, the "same place?" search,
no secret or name leaks."""
import io
import json
import os
import shutil
import socket
import subprocess
import sys
import tempfile
import threading
import time
import types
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

SECRET = "fake-secret-7f3a9c"
os.environ.update(CLOUDINARY_CLOUD_NAME="fake-cloud", CLOUDINARY_API_KEY="fake-key-123",
                  CLOUDINARY_API_SECRET=SECRET)

import psycopg  # noqa: E402
import tvna.web.app as app  # noqa: E402
from tvna import matching  # noqa: E402
from fake_stores import BrokenStore, FakeClipStore, FakeFinalStore, FakePlaceStore, StoredClip, connect  # noqa: E402
import tvna.review as tr  # noqa: E402
from tvna.common import CATEGORIES, load_areas  # noqa: E402

WORK = Path(tempfile.mkdtemp(prefix="tvna-test-"))
CLIPS, STATIC, PLACES = FakeClipStore(), WORK / "review", FakePlaceStore()
connect(CLIPS, PLACES, matching)
AREAS = load_areas(PIPE / "data/reference/areas.json")
DATA_BEFORE = {p: p.stat().st_mtime_ns for p in (PIPE / "data").rglob("*") if p.is_file()}
NAME = "Dara Testname"

results = []
def check(name, cond, detail=""):
    results.append(bool(cond))
    print(("PASS " if cond else "FAIL ") + name + ("" if cond else f"\n     {detail}"))

def place(**over):
    p = json.loads((PIPE / "templates/tvna_clip_place_template.json").read_text(encoding="utf-8"))
    p.update(place_name="Hanjan Coffee", category="restaurant", speaker_opinion="Great Korean food.",
             completeness=0.67, missing_fields=["area"], verification_status="needs_review", flags=["name_from_caption"])
    p.update(over)
    return p

def clip_file(name, places, caption="A long caption " * 20, duplicate_of=None):
    """A clip in the fake store."""
    c = json.loads((PIPE / "templates/tvna_clip_template.json").read_text(encoding="utf-8"))
    c["clip_id"] = name
    c["source"]["caption"] = caption
    c["fields"] = places
    if duplicate_of:
        c["duplicate_of"] = duplicate_of
    CLIPS.save(c)
    return StoredClip(CLIPS, name)

P2 = clip_file("PP-002", [place(), place(place_name="Old Shop", verification_status="rejected"),
                          place(place_name="Bad Area", area="BKK1")])
clip_file("PP-003", None)
clip_file("PP-005", ["not a place"], caption=None)
P10 = clip_file("PP-010", [place(place_name="Ten")])
# PP-011: verified places with place_ids, to check photo_count and published (tvna_p_0004 is in the dataset below).
clip_file("PP-011", [place(place_name="Done Place", verification_status="verified", place_id="tvna_p_0004"),
                     place(place_name="No Photo", verification_status="verified", place_id="tvna_p_0002"),
                     place(place_name="No File", verification_status="verified", place_id="tvna_p_0404"),
                     place(place_name="Unmatched")])
# PP-012: a verified, unmatched place (place 1 named, place 2 nameless) to exercise the "new place" route.
clip_file("PP-012", [place(place_name="Fresh Spot", verification_status="verified", area="Chamkar Mon",
                           google_maps_url="https://www.google.com/maps?cid=1005"),
                     place(place_name=None, verification_status="verified")])
clip_file("PP-006", [place()], duplicate_of="PP-002")
clip_file("PP-ABC", [place()])
clip_file("notes", [place()])
STATIC.mkdir()
(STATIC / "index.html").write_text("<!doctype html><title>TvNa review</title>", encoding="utf-8")
(STATIC / "style.css").write_text("body{}", encoding="utf-8")
(STATIC / "tool.py").write_text("print('no')", encoding="utf-8")
(WORK / "secret.json").write_text('{"secret": true}', encoding="utf-8")
(STATIC / "link.json").symlink_to(WORK / "secret.json")

def place_entry(place_id, name, aliases=(), maps=None, photos=None, store=PLACES):
    entry = {"place_id": place_id, "place_name": name, "aliases": list(aliases), "area": "Chamkar Mon",
             "google_maps_url": maps, "photos": photos}
    store.save(entry)

PHOTO = {"url": "https://res.cloudinary.com/x/a.jpg", "source": "Google Maps", "credit": "A"}
place_entry("tvna_p_0001", "Hanjang Coffee & Eatery", ["Hanjang Coffee & Eatery", "Hanjan"],
            "https://www.google.com/maps?cid=1002", [PHOTO, dict(PHOTO, url="https://res.cloudinary.com/x/b.jpg")])
place_entry("tvna_p_0002", "Tea Kingdom", photos=[])
place_entry("tvna_p_0003", "Brown Coffee", maps="https://www.google.com/maps?cid=1004")
place_entry("tvna_p_0004", "Ha", photos=[PHOTO])
place_entry("tvna_p_0005", "ហាងកាហ្វេ", photos="not a list")
place_entry("tvna_p_0006", "Uratei BBQ", maps="https://www.google.com/maps/place/Uratei+BBQ/data=!3m5!1s0x3109514b45efb075:0x7d368129ef112630")

FINAL = FakeFinalStore()  # the published rows: tvna_p_0004 is live with PP-011's mention, so its clip place drops off the list
FINAL.set_mentions("tvna_p_0004", [{"clip_id": "PP-011"}])
FINAL.set_mentions("tvna_p_0099", [])

LOG = io.StringIO()
sys.stderr = LOG
server = app.ReviewServer(0, CLIPS, PLACES, PIPE / "data/reference/areas.json", static_dir=STATIC,
                          final=FINAL)
PORT = server.server_port
threading.Thread(target=server.serve_forever, daemon=True).start()
BASE = f"http://127.0.0.1:{PORT}"
SEEN = []

def call(path, body=None, headers=None, raw=None, method=None):
    """(status, answer as JSON or bytes, headers). body is sent as JSON; raw as bytes."""
    data = raw if raw is not None else (None if body is None else json.dumps(body).encode())
    head = {"Content-Type": "application/json"} if data is not None else {}
    head.update(headers or {})
    request = urllib.request.Request(BASE + path, data=data, headers=head, method=method)
    try:
        with urllib.request.urlopen(request, timeout=10) as r:
            status, content, got = r.status, r.read(), r.headers
    except urllib.error.HTTPError as e:
        status, content, got = e.code, e.read(), e.headers
    SEEN.append(content.decode("utf-8", "replace") + str(got))
    try:
        return status, json.loads(content), got
    except ValueError:
        return status, content, got

def version(stored):
    return tr.clip_version(CLIPS.get(stored.clip_id))

def save(clip_id, number, changes, ver, **kw):
    return call(f"/api/clips/{clip_id}/places/{number}", {"version": ver, "changes": changes}, **kw)

# 1. list
status, ans, head = call("/api/clips")
clips = {c["clip_id"]: c for c in ans["clips"]} if status == 200 else {}
check("1 list: only PP-NNN clips, in number order (not a duplicate_of clip, PP-ABC, notes)",
      [c["clip_id"] for c in ans["clips"]] == ["PP-002", "PP-003", "PP-005", "PP-010", "PP-011", "PP-012"], ans)
c2 = clips.get("PP-002", {})
check("1 list: caption start (100 characters)", c2.get("caption") == ("A long caption " * 20).strip()[:100], c2)
check("1 list: each place with number, name, status, place_id, group and problem count",
      [(p["number"], p["place_name"], p["verification_status"], p["place_id"], p["group"]) for p in c2["places"]]
      == [(1, "Hanjan Coffee", "needs_review", None, "to_review"), (2, "Old Shop", "rejected", None, "rejected"),
          (3, "Bad Area", "needs_review", None, "problems")] and c2["places"][2]["problems"] == 1
      and c2["places"][0]["problems"] == 0, c2)
check("1 list: stage 4 not run -> places null", clips["PP-003"]["places"] is None, clips["PP-003"])
check("1 list: a place that is not {...} -> problems; no caption -> null",
      clips["PP-005"]["places"] == [{"number": 1, "place_name": None, "verification_status": None,
                                     "place_id": None, "photo_count": None, "published": False,
                                     "place_published": False, "group": "problems", "problems": 1}]
      and clips["PP-005"]["caption"] is None,
      clips["PP-005"])
c11 = clips.get("PP-011", {})
check("1 list: photo_count, published and place_published per place (real id only; no place in the DB or no id -> null/false)",
      [(p["place_id"], p["photo_count"], p["published"], p["place_published"]) for p in c11.get("places", [])]
      == [("tvna_p_0004", 1, True, True), ("tvna_p_0002", 0, False, False), ("tvna_p_0404", None, False, False),
          (None, None, False, False)], c11)
check("1 answers are JSON, not cached, with safe headers",
      head["Content-Type"] == "application/json; charset=utf-8" and head["Cache-Control"] == "no-store"
      and head["X-Content-Type-Options"] == "nosniff" and "default-src 'self'" in head["Content-Security-Policy"], head)

# 2. one clip
status, ans, _ = call("/api/clips/PP-002")
check("2 one clip: the whole file and its version", status == 200 and ans["clip"] == json.loads(P2.read_text())
      and ans["version"] == version(P2), (status, ans))
check("2 one clip: each place's group, problems and what is left to fill", [p["number"] for p in ans["places"]] == [1, 2, 3]
      and ans["places"][0]["group"] == "to_review" and "area" in ans["places"][0]["to_fill"]
      and ans["places"][1]["to_fill"] is None and "BKK1" in ans["places"][2]["problems"][0], ans["places"])
for clip_id in ["PP-ABC", "pp-002", "PP-002.json", "PP-", "..%2F..%2Ftvna_common", "PP-%D9%A3", "PP-002%00"]:
    status, ans, _ = call(f"/api/clips/{clip_id}")
    check(f"2 bad id {clip_id!r}: 404", status == 404 and "not a clip id" in ans["error"], (status, ans))
for clip_id, why in [("PP-099", "not in the database"), ("PP-006", "a duplicate_of clip")]:
    status, ans, _ = call(f"/api/clips/{clip_id}")
    check(f"2 {clip_id} ({why}): 404", status == 404 and f"There is no clip {clip_id}" in ans["error"], (status, ans))
for clip_id, wanted in [("PP-003", "has no places yet")]:
    status, ans, _ = call(f"/api/clips/{clip_id}")
    check(f"2 {clip_id} can't be reviewed: 422 with the reason", status == 422 and wanted in ans["error"], (status, ans))

# 5. routes and methods
for path, method, code in [("/api/nope", "GET", 404), ("/api/clips/PP-002/places/x", "POST", 404),
                           ("/api/clips/PP-002/places/12345", "POST", 404), ("/api/clips/PP-002/places/1", "GET", 405),
                           ("/api/clips", "POST", 405), ("/api/texts", "POST", 405), ("/index.html", "POST", 405)]:
    status, ans, _ = call(path, {} if method == "POST" else None, method=method)
    check(f"5 {method} {path}: {code}", status == code and isinstance(ans, dict) and ans.get("error"), (status, ans))
status, ans, _ = call("/api/texts")
check("5 texts: the same as tvna/web/static/texts_en.json", status == 200
      and ans == json.loads((PIPE / "tvna/web/static/texts_en.json").read_text(encoding="utf-8")))
status, ans, _ = call("/api/choices")
check("5 choices: districts, categories, the statuses a person may set, the reviewers", status == 200
      and ans["areas"] == AREAS and ans["categories"] == CATEGORIES
      and ans["statuses"] == ["verified", "needs_review", "rejected"] and ans["reviewers"] == ["Titi", "Rak", "Reach"],
      ans)

# 6. only this computer
raw = P2.read_bytes()
for headers, why in [({"Host": "evil.example"}, "another Host"), ({"Host": f"evil.example:{PORT}"}, "rebound name"),
                     ({"Host": f"127.0.0.1:{PORT + 1}"}, "another port"), ({"Origin": "http://evil.example"}, "Origin"),
                     ({"Origin": "null"}, "Origin null"), ({"Origin": f"https://127.0.0.1:{PORT}"}, "https Origin"),
                     ({"Origin": f"http://127.0.0.1:{PORT}.evil.example"}, "lookalike Origin")]:
    for path in ["/api/clips", "/index.html"]:
        status, ans, _ = call(path, headers=headers)
        check(f"6 GET {path} with {why}: 403", status == 403 and "only answers on this computer" in ans["error"],
              (status, ans))
    status, ans, _ = save("PP-002", 1, {"place_name": "Evil"}, version(P2), headers=headers)
    check(f"6 POST with {why}: 403, nothing saved", status == 403 and P2.read_bytes() == raw, (status, ans))
for headers in [{"Host": f"localhost:{PORT}"}, {"Origin": f"http://127.0.0.1:{PORT}"},
                {"Host": f"LOCALHOST:{PORT}", "Origin": f"http://localhost:{PORT}"}]:
    status, _, _ = call("/api/clips", headers=headers)
    check(f"6 this page ({headers}): 200", status == 200, status)
status, ans, _ = save("PP-002", 2, {"notes": "from the page"}, version(P2), headers={"Origin": f"http://127.0.0.1:{PORT}"})
check("6 POST from this page's Origin: saved", status == 200 and ans["saved"], (status, ans))

# 7. static files
status, content, head = call("/")
check("7 / -> tvna/web/static/index.html as HTML", status == 200 and b"TvNa review" in content
      and head["Content-Type"] == "text/html; charset=utf-8", (status, content))
status, content, head = call("/style.css")
check("7 /style.css as CSS", status == 200 and content == b"body{}" and head["Content-Type"].startswith("text/css"))
for path in ["/../secret.json", "/%2e%2e/secret.json", "/..%2fsecret.json", "/%2e%2e%2f%2e%2e/app.py",
             "/tool.py", "/missing.js", "/%00index.html", "/..\\secret.json", "/" + str(WORK / "secret.json"),
             "//etc/passwd", "/link.json"]:
    status, ans, _ = call(path)
    check(f"7 {path}: 404", status == 404 and isinstance(ans, dict) and "secret" not in json.dumps(ans), (status, ans))

# 8. a crash in one request
real_check = app.check_place
def broken(place, areas):
    raise RuntimeError(f"boom {NAME}")
app.check_place = broken
status, ans, _ = call("/api/clips/PP-010")
app.check_place = real_check
check("8 an unexpected error: 500, a plain message, no details", status == 500
      and "Something went wrong" in ans["error"] and NAME not in json.dumps(ans), (status, ans))
status, _, _ = call("/api/clips")
check("8 the server still answers after it", status == 200)

# 9. command line
import argparse  # noqa: E402
import copy  # noqa: E402
try:
    app.run(argparse.Namespace(port=PORT, areas=PIPE / "data/reference/areas.json"), CLIPS, PLACES)
    busy = None
except SystemExit as e:
    busy = str(e.code)
check("9 port busy: says so and how to pick another", busy and f"Port {PORT} is busy" in busy
      and f"--port {PORT + 1}" in busy, busy)
for gone in ("--clips-dir", "--places-dir"):
    answer = subprocess.run([sys.executable, "-m", "tvna.web.app", gone, str(WORK / "none")],
                            cwd=PIPE, capture_output=True, text=True, timeout=30)
    check(f"9 {gone} is gone: refused before the database is touched", answer.returncode == 2
          and "unrecognized arguments" in answer.stderr, answer)

# 11. "same place?" search and the transcript sentences
from urllib.parse import urlencode  # noqa: E402
def search(*names, maps=None):
    query = [("q", n) for n in names] + ([("maps", maps)] if maps is not None else [])
    status, ans, _ = call("/api/places?" + urlencode(query))
    return status, ans, [(f["place_id"], f["why"]) for f in ans.get("places", [])] if status == 200 else None
status, ans, found = search("Hanjan Coffee")
first = ans["places"][0] if found else {}
check("11 search by a name: the alike place with its names, district, link, photo count, why and score",
      found == [("tvna_p_0001", "name")] and first["place_name"] == "Hanjang Coffee & Eatery"
      and first["aliases"] == ["Hanjang Coffee & Eatery", "Hanjan"] and first["area"] == "Chamkar Mon"
      and first["google_maps_url"] == "https://www.google.com/maps?cid=1002" and first["photos"] == 2
      and isinstance(first["score"], int), ans)
status, ans, found = search("Hanjan Coffee", maps=" https://www.google.com/maps?cid=1004 ")
check("11 the same Maps link comes first (score 100), then names", found == [("tvna_p_0003", "link"),
      ("tvna_p_0001", "name")] and ans["places"][0]["score"] == 100 and ans["places"][0]["photos"] == 0, ans)
status, ans, found = search("Unrelated", maps="https://www.google.com/maps?cid=1002")
check("11 a link match alone is enough", found == [("tvna_p_0001", "link")], ans)
status, ans, found = search("Totally Different", maps="https://www.google.com/maps/place/Uraetei+Lite+TTP/@11.5,104.9,14z/data=!4m6!1s0x3109514b45efb075:0x7d368129ef112630?entry=ttu")
check("11 a different full link with the same place code still matches by link",
      found == [("tvna_p_0006", "link")] and ans["places"][0]["score"] == 100, ans)
status, ans, found = search("Totally Different", maps="https://maps.app.goo.gl/anything")
check("11 a short Share link is not opened: no match by link, no internet", found == [] and OUTSIDE == [], (ans, OUTSIDE))
status, ans, found = search("coffee")
check("11 one name inside another counts (3+ letters), best score first",
      sorted(found) == [("tvna_p_0001", "name"), ("tvna_p_0003", "name")]
      and ans["places"][0]["score"] >= ans["places"][1]["score"], ans)
status, ans, found = search("Hanjan Coffee", "Tea Kingdom")
check("11 several names: each one is searched", sorted(found) == [("tvna_p_0001", "name"), ("tvna_p_0002", "name")],
      ans)
status, ans, found = search("Kingdom Tea")
check(f"11 a score of exactly {app.SEARCH_SCORE} is shown", found == [("tvna_p_0002", "name")]
      and ans["places"][0]["score"] == app.SEARCH_SCORE, ans)
status, ans, found = search("Tee Kingx")
check(f"11 a score under {app.SEARCH_SCORE} is not", found == [], ans)
status, ans, found = search("Ha Long Bay Seafood")
check("11 a 2-letter name is not 'inside' a longer one", found == [], ans)
status, ans, found = search("ហាងកាហ្វេ")
check("11 a Khmer name; photos not a list -> null", found == [("tvna_p_0005", "name")]
      and ans["places"][0]["photos"] is None, ans)
for names, why in [((), "no name, no link"), (("",), "empty"), (("   ", "📍"), "spaces and only an emoji")]:
    status, ans, found = search(*names, maps="")
    check(f"11 {why}: 200, no places", status == 200 and found == [], (status, ans))
many = FakePlaceStore()
for n in range(12):
    place_entry(f"tvna_p_{n + 1:04d}", f"Coffee Shop {n}", store=many)
server.places = many
status, ans, found = search("Coffee Shop")
check(f"11 at most {app.SEARCH_LIMIT} places", status == 200 and len(found) == app.SEARCH_LIMIT, ans)
server.places = FakePlaceStore()
status, ans, found = search("Coffee Shop")
check("11 no places in the database yet: 200, no places", status == 200 and found == [], (status, ans))
server.places = BrokenStore(psycopg.OperationalError("secret-host refused"))
status, ans, found = search("Coffee Shop")
check("11 the database does not answer: 503, a plain message, no details", status == 503
      and "database did not answer" in ans["error"] and "secret-host" not in json.dumps(ans), (status, ans))
status, ans, _ = call("/api/clips")
check("11 the same on the clip list: 503", status == 503, (status, ans))
status, ans, _ = call("/api/places/tvna_p_0001/photos")
check("11 the same on a photo page: 503", status == 503, (status, ans))
server.places = PLACES
status, ans, _ = call("/api/places", {}, method="POST")
check("11 POST /api/places: 405", status == 405, (status, ans))

clip10 = json.loads(P10.read_text())
for stt, wanted, why in [({"transcript": "Hello there. Next stop is Tea Kingdom!\nបាទ ថ្ងៃ នេះ។"},
                          [{"id": 0, "text": "Hello there."}, {"id": 1, "text": "Next stop is Tea Kingdom!"},
                           {"id": 2, "text": "បាទ ថ្ងៃ នេះ។"}], "numbered as stage 4 gave them to Gemini"),
                         ({"transcript": None}, [], "no transcript"), ({"transcript": "  "}, [], "empty transcript"),
                         ("broken", [], "stt not {...}"), (None, [], "stt null")]:
    clip10["stt"] = stt
    P10.write_text(json.dumps(clip10), encoding="utf-8")
    status, ans, _ = call("/api/clips/PP-010")
    check(f"11 one clip's sentences: {why}", status == 200 and ans["segments"] == wanted, (status, ans))

# 12. the page's texts
import re  # noqa: E402
TEXTS = json.loads((PIPE / "tvna/web/static/texts_en.json").read_text(encoding="utf-8"))
used = set()
for page in (PIPE / "tvna/web/static").glob("*.html"):
    used |= set(re.findall(r'data-text="([^"]+)"', page.read_text(encoding="utf-8")))
for script in (PIPE / "tvna/web/static").glob("*.js"):
    used |= set(re.findall(r'\bt\("([^"]+)"', script.read_text(encoding="utf-8")))
check("12 every text the pages use is in tvna/web/static/texts_en.json", used and not used - set(TEXTS), sorted(used - set(TEXTS)))
check("12 the pages load no script or style from another site, and have none inline",
      not any(re.search(r"<script>|<style|style=|src=\"https?:|href=\"https?:[^\"]*\.css", p.read_text(encoding="utf-8"))
              for p in (PIPE / "tvna/web/static").glob("*.html")))

# 3. save
ver = version(P2)
status, ans, _ = save("PP-002", 1, {"area": " chamkar mon ", "cleaned_by": NAME, "category": ["cafe", " cafe "]}, ver)
saved = json.loads(P2.read_text())["fields"][0]
check("3 save: 200, cleaned values saved, the new version and the place sent back",
      status == 200 and ans["saved"] and saved["area"] == "Chamkar Mon" and saved["cleaned_by"] == NAME
      and saved["category"] == ["cafe"] and ans["version"] == version(P2) and ans["place"] == saved, (status, ans))
check("3 save: the saved place's group and problems (a name but still needs_review, no note)",
      ans["group"] == "problems" and ans["to_fill"] is None and "cleaned_by is filled" in ans["problems"][0], ans)
raw = P2.read_bytes()
status, ans, _ = save("PP-002", 1, {"area": "Chamkar Mon", "cleaned_by": NAME}, version(P2))
check("3 saving the same again: saved false, the file not written", status == 200 and ans["saved"] is False
      and P2.read_bytes() == raw and ans["version"] == version(P2), (status, ans))
status, ans, _ = save("PP-002", 1, {"place_name": "Too Late"}, ver)
check("3 an old version: 409, nothing saved", status == 409 and "changed since you opened it" in ans["error"]
      and P2.read_bytes() == raw, (status, ans))
for number, changes, wanted in [(1, {"area": "BKK1"}, "is not one of the 14 districts"),
                                (1, {"flags": []}, "can't be changed here"),
                                (1, {"verification_status": "verified"}, "Can't verify yet"),
                                (9, {"place_name": "x"}, "There is no place 9"),
                                (1, ["place_name"], "The changes must be")]:
    status, ans, _ = save("PP-002", number, changes, version(P2))
    check(f"3 refused {changes} on place {number}: 400, nothing saved", status == 400 and wanted in ans["error"]
          and P2.read_bytes() == raw, (status, ans))
for body, why in [({"changes": {}}, "no version"), ({"version": 5, "changes": {}}, "version not text"),
                  ({"version": version(P2)}, "no changes"), (["x"], "not {...}")]:
    status, ans, _ = call("/api/clips/PP-002/places/1", body)
    check(f"3 bad body ({why}): 400", status == 400 and "Send {" in ans["error"] and P2.read_bytes() == raw, (status, ans))
for data, why in [(b'{"version": "x",}', "broken JSON"), (b"\xff\xfe", "not UTF-8"), (b"", "empty")]:
    status, ans, _ = call("/api/clips/PP-002/places/1", raw=data)
    check(f"3 {why}: 400", status == 400 and "not valid JSON" in ans["error"] and P2.read_bytes() == raw, (status, ans))
status, ans, _ = call("/api/clips/PP-002/places/1", raw=b"{}", headers={"Content-Length": str(app.MAX_BODY + 1)})
check("3 a body over 64 KB: 413, nothing read or saved", status == 413 and "too big" in ans["error"]
      and P2.read_bytes() == raw, (status, ans))
status, ans, _ = call("/api/clips/PP-002/places/1", raw=b"{}", headers={"Content-Length": "-1"})
check("3 a wrong Content-Length: 400", status == 400 and "Content-Length" in ans["error"], (status, ans))
status, ans, _ = call("/api/clips/PP-002/places/1", raw=b"x" * app.MAX_BODY)
check("3 a body of exactly 64 KB is read (then refused as bad JSON)", status == 400 and "not valid JSON" in ans["error"],
      (status, ans))
for ctype in ["text/plain", "application/x-www-form-urlencoded", "multipart/form-data; boundary=x"]:
    status, ans, _ = save("PP-002", 1, {"place_name": "Form"}, version(P2), headers={"Content-Type": ctype})
    check(f"3 POST as {ctype.split(';')[0]}: 403, nothing saved", status == 403 and "as JSON" in ans["error"]
          and P2.read_bytes() == raw, (status, ans))
for clip_id, code in [("PP-ABC", 404), ("PP-099", 404), ("PP-006", 404)]:
    status, ans, _ = save(clip_id, 1, {"place_name": "x"}, "x")
    check(f"3 save to {clip_id}: {code}", status == code, (status, ans))
check("3 nothing written to the duplicate clip", CLIPS.get("PP-006")["fields"][0]["place_name"] == "Hanjan Coffee")

# 3c. new place (5c): a verified, unmatched place gets a real place file + id written into the clip
P12 = StoredClip(CLIPS, "PP-012")
def new_place(clip_id, number, body, **kw):
    return call(f"/api/clips/{clip_id}/places/{number}/new-place", body, **kw)
status, ans, _ = new_place("PP-012", 1, {"version": version(P12)})
newid = ans.get("place_id") if status == 200 else None
check("3c new place: 200, a real tvna_p id, written into the clip, with a new place file",
      status == 200 and ans["saved"] and app.PLACE_ID.fullmatch(newid or "")
      and json.loads(P12.read_text())["fields"][0]["place_id"] == newid
      and PLACES.get(newid) is not None and ans["version"] == version(P12), (status, ans))
if newid:
    pf = PLACES.get(newid)
    check("3c the new place file: name, the clip's district and Maps link, the clip's name as an alias, no photos",
          pf["place_name"] == "Fresh Spot" and pf["area"] == "Chamkar Mon"
          and pf["google_maps_url"] == "https://www.google.com/maps?cid=1005" and pf["photos"] == []
          and "Fresh Spot" in pf["aliases"], pf)
    check("3c the new id is a fresh id, not one of the existing places",
          newid not in {"tvna_p_0001", "tvna_p_0002", "tvna_p_0003", "tvna_p_0004", "tvna_p_0005"}, newid)
raw12 = P12.read_bytes()
status, ans, _ = new_place("PP-012", 1, {"version": version(P12)})
check("3c new place again on the now-matched place: 400 (already has an id), nothing written",
      status == 400 and "already has a place id" in ans["error"] and P12.read_bytes() == raw12, (status, ans))
status, ans, _ = new_place("PP-012", 2, {"version": version(P12)})
check("3c new place on a nameless place: 400, nothing written",
      status == 400 and "no name" in ans["error"] and P12.read_bytes() == raw12, (status, ans))
status, ans, _ = new_place("PP-002", 1, {"version": version(P2)})
check("3c new place on a place not verified: 400", status == 400 and "verified" in ans["error"], (status, ans))
status, ans, _ = new_place("PP-012", 1, {})
check("3c new place with no version: 400", status == 400 and "Send {" in ans["error"], (status, ans))
status, ans, _ = new_place("PP-012", 1, {"version": "stale"})
check("3c new place with an old version: 409", status == 409 and "changed since you opened it" in ans["error"], (status, ans))
clip_file("PP-013", [place(place_name="Atomic Spot", verification_status="verified", area="Chamkar Mon")])
places_before, clips_before = PLACES.snapshot(), CLIPS.snapshot()
real_clip_save, CLIPS.save = CLIPS.save, lambda clip: (_ for _ in ()).throw(psycopg.OperationalError("write failed"))
matching.write_clip = lambda cur, clip: CLIPS.save(clip)
status, ans, _ = new_place("PP-013", 1, {"version": version(StoredClip(CLIPS, "PP-013"))})
CLIPS.save = real_clip_save
matching.write_clip = lambda cur, clip: CLIPS.save(clip)
check("3c new place: the place and the clip are written together (the clip fails -> no place, no clip change)",
      status == 503 and PLACES.snapshot() == places_before and CLIPS.snapshot() == clips_before, (status, ans))
status, ans, _ = new_place("PP-099", 1, {"version": "x"})
check("3c new place on no such clip: 404", status == 404, (status, ans))
status, ans, _ = call("/api/clips/PP-012/places/1/new-place", None, method="GET")
check("3c GET new-place: 405", status == 405, (status, ans))

# 3d. publish (stage 6): stage 6 is called with the named clip ids and --areas (the real run would open the dev DB)
CALLS = []
def fake_run(argv, **kw):
    CALLS.append(argv)
    if FAKE["timeout"]:
        raise subprocess.TimeoutExpired(argv, 1)
    return subprocess.CompletedProcess(argv, FAKE["code"], stdout="Built 1 places from 1 clips\n", stderr=FAKE["err"])
FAKE = {"code": 0, "err": "", "timeout": False}
real_run, app.subprocess.run = app.subprocess.run, fake_run
status, ans, _ = call("/api/publish", {"clips": ["PP-011"]})
argv = CALLS[0] if CALLS else []
check("3d publish: 200, ok, the build's output", status == 200 and ans == {"ok": True, "output": "Built 1 places from 1 clips",
      "error": None}, (status, ans))
check("3d publish calls stage 6 as a module", argv[1:3] == ["-m", app.STAGE6], argv)
check("3d publish calls stage 6 with the clip id and --areas (no output file)",
      argv[3] == "PP-011" and [a for a in argv[3:] if a.startswith("--")] == ["--areas"] and len(argv) == 6
      and argv[5].endswith("areas.json"), argv)
FAKE.update(code=1, err="No places in the database.")
status, ans, _ = call("/api/publish", {"clips": ["PP-011"]})
check("3d publish that fails: 200, ok false, the error text", status == 200 and ans["ok"] is False
      and ans["error"] == "No places in the database.", (status, ans))
FAKE["timeout"] = True
status, ans, _ = call("/api/publish", {"clips": ["PP-011"]})
check("3d publish too slow: 504", status == 504, (status, ans))
app.subprocess.run = real_run
status, ans, _ = call("/api/publish", {"x": 1}, method="GET")
check("3d GET /api/publish: 405", status == 405, (status, ans))
status, ans, _ = call("/api/publish", raw=b"[1]")
check("3d publish with a body that is not {...}: 400", status == 400, (status, ans))
n_calls = len(CALLS)
for label, bad in (("no clips key", {}), ("empty list", {"clips": []}), ("null", {"clips": None}), ("not a list", {"clips": "PP-011"}),
                   ("not text", {"clips": [5]})):
    status, ans, _ = call("/api/publish", bad)
    check(f"3d publish with {label}: 400, stage 6 not run", status == 400 and len(CALLS) == n_calls, (status, ans))
for label, bad in (("a clip that does not exist", "PP-999"), ("an empty clip id", ""), ("a bad clip id", "x/../y")):
    status, ans, _ = call("/api/publish", {"clips": ["PP-011", bad]})
    check(f"3d publish naming {label}: 404, stage 6 not run", status == 404 and len(CALLS) == n_calls, (status, ans))

# 3e. preview (Step 2): the records stage 6 would build for one clip, read-only
rows_before = copy.deepcopy(FINAL.rows)
status, ans, _ = call("/api/clips/PP-011/preview")
check("3e preview: 200, only this clip's publishable place, with its place number",
      status == 200 and [p["place_id"] for p in ans["places"]] == ["tvna_p_0004"]
      and ans["places"][0]["numbers"] == [1] and ans["places"][0]["place_name"] == "Ha"
      and ans["places"][0]["area"] == "Chamkar Mon" and ans["places"][0]["category"] == ["restaurant"],
      (status, ans))
check("3e preview: warnings about this clip's places (no photo, no place in the DB)",
      any("tvna_p_0002" in w and "no photo yet" in w for w in ans["warnings"])
      and any("tvna_p_0404" in w and "no place in the database" in w for w in ans["warnings"]), ans.get("warnings"))
check("3e preview: the published table is not written", FINAL.rows == rows_before)
for clip_id, code, wanted in [("PP-002", 200, None), ("PP-ABC", 404, "not a clip id"),
                              ("PP-099", 404, "There is no clip PP-099"), ("PP-006", 404, "There is no clip PP-006"),
                              ("PP-003", 422, "has no places yet")]:
    status, ans, _ = call(f"/api/clips/{clip_id}/preview")
    check(f"3e preview {clip_id}: {code}" + ("" if wanted is None else f" ({wanted})"),
          status == code and (wanted is None or wanted in ans["error"]), (status, ans))
status, ans, _ = call("/api/clips/PP-002/preview")
check("3e preview: a clip with no publishable place -> 200 and an empty list",
      status == 200 and ans["places"] == [] and ans["warnings"] == [], (status, ans))
status, ans, _ = call("/api/clips/PP-011/preview", {}, method="POST")
check("3e POST preview: 405", status == 405, (status, ans))

# 3e. save + sync: an edit of a published place also updates the place record
place_entry("tvna_p_0020", "Sync Place", maps="https://www.google.com/maps?cid=1001", photos=[PHOTO])
P14 = clip_file("PP-014", [place(place_name="Sync Place", verification_status="verified", cleaned_by="Titi",
                                 area="Chamkar Mon", google_maps_url="https://www.google.com/maps?cid=1001",
                                 place_id="tvna_p_0020")])
status, ans, _ = save("PP-014", 1, {"place_name": "Sync Place Renamed"}, version(P14))
after = PLACES.get("tvna_p_0020") or {}
check("3e save+sync: the clip is saved, the place name updated, the old name kept as an alias",
      status == 200 and ans["saved"]
      and json.loads(P14.read_text())["fields"][0]["place_name"] == "Sync Place Renamed"
      and after.get("place_name") == "Sync Place Renamed" and "Sync Place" in after.get("aliases", []),
      (status, ans, after))
raw_places = PLACES.snapshot()
status, ans, _ = save("PP-014", 1, {"place_name": "Sync Place Renamed"}, version(P14))
check("3e saving the same again: no clip write and no place write",
      status == 200 and ans["saved"] is False and PLACES.snapshot() == raw_places, (status, ans))

P15 = clip_file("PP-015", [place(place_name="Hanjang Coffee & Eatery", verification_status="needs_review",
                                 place_id="tvna_p_0001", area="Chamkar Mon",
                                 google_maps_url="https://www.google.com/maps?cid=1002")])
before = PLACES.get("tvna_p_0001")
status, ans, _ = save("PP-015", 1, {"place_name": "Not Synced"}, version(P15))
check("3e a place that is not verified: the clip saves, the place record is not touched",
      status == 200 and ans["saved"] and PLACES.get("tvna_p_0001") == before, (status, ans))

P16 = clip_file("PP-016", [place(place_name="New Spot", verification_status="verified", cleaned_by="Titi",
                                 area="Chamkar Mon", google_maps_url="https://www.google.com/maps?cid=1003",
                                 place_id="new")])
before = PLACES.snapshot()
status, ans, _ = save("PP-016", 1, {"place_name": "New Spot Renamed"}, version(P16))
check("3e a place without a real place_id: the clip saves, no place is touched",
      status == 200 and ans["saved"] and PLACES.snapshot() == before, (status, ans))

# 3e. sync_place on its own: every field filled / null / "" / missing key (skip if done)
SYNC = types.SimpleNamespace(places=FakePlaceStore())
SYNC.places.save({"place_id": "tvna_p_0030", "place_name": "Skip Test", "aliases": [], "area": None,
                  "google_maps_url": None, "photos": [PHOTO]})
saves = []
real_place_save = SYNC.places.save
SYNC.places.save = lambda entry: (saves.append(entry["place_id"]), real_place_save(entry))
for label, extra in [("null", {"google_maps_url": None, "area": None}),
                     ("empty", {"google_maps_url": "", "area": ""}), ("missing keys", {})]:
    saves.clear()
    check(f"3e sync skip if done ({label}): no place write",
          tr.sync_place(SYNC, "tvna_p_0030", {"place_name": "Skip Test", **extra}) is False and saves == [], saves)
for label, place_value in [("null", {"place_name": None}), ("empty", {"place_name": ""}), ("missing", {})]:
    saves.clear()
    check(f"3e sync with a {label} name: no place write",
          tr.sync_place(SYNC, "tvna_p_0030", {**place_value, "google_maps_url": None, "area": None}) is False
          and saves == [], saves)
saves.clear()
check("3e sync writes a changed name, link and district; the old name becomes an alias",
      tr.sync_place(SYNC, "tvna_p_0030", {"place_name": "Skip Test 2", "google_maps_url": "https://www.google.com/maps?cid=1003",
                                         "area": "Daun Penh"}) is True
      and saves == ["tvna_p_0030"]
      and SYNC.places.get("tvna_p_0030")["place_name"] == "Skip Test 2"
      and "Skip Test" in SYNC.places.get("tvna_p_0030")["aliases"]
      and SYNC.places.get("tvna_p_0030")["area"] == "Daun Penh"
      and SYNC.places.get("tvna_p_0030")["google_maps_url"] == "https://www.google.com/maps?cid=1003",
      SYNC.places.get("tvna_p_0030"))
saves.clear()
check("3e sync again with the same values: no place write",
      tr.sync_place(SYNC, "tvna_p_0030", {"place_name": "Skip Test 2",
                                         "google_maps_url": "https://www.google.com/maps?cid=1003",
                                         "area": "Daun Penh"}) is False and saves == [])
saves.clear()
check("3e sync with a case-only name change updates place_name without adding an alias",
      tr.sync_place(SYNC, "tvna_p_0030", {"place_name": "skip test 2",
                                         "google_maps_url": "https://www.google.com/maps?cid=1003",
                                         "area": "Daun Penh"}) is True
      and SYNC.places.get("tvna_p_0030")["place_name"] == "skip test 2"
      and "Skip Test 2" not in SYNC.places.get("tvna_p_0030")["aliases"],
      SYNC.places.get("tvna_p_0030"))
saves.clear()
check("3e sync for a place that is not in the database: nothing written",
      tr.sync_place(SYNC, "tvna_p_9999", {"place_name": "Ghost"}) is False and saves == [])

# 4. two people saving the same place at the same moment
real_save = CLIPS.save
def slow_save(clip):
    time.sleep(0.3)
    real_save(clip)
CLIPS.save = slow_save
ver10, answers = version(P10), []
threads = [threading.Thread(target=lambda n=n: answers.append(save("PP-010", 1, {"place_name": n}, ver10)))
           for n in ("From A", "From B")]
for th in threads:
    th.start()
for th in threads:
    th.join()
CLIPS.save = real_save
check("4 two saves at once with the same version: one 200, the other 409",
      sorted(a[0] for a in answers) == [200, 409]
      and json.loads(P10.read_text())["fields"][0]["place_name"] in ("From A", "From B"), answers)

server.shutdown()
server.server_close()
sys.stderr = sys.__stderr__
log = LOG.getvalue()

# 10. nothing leaks
check("10 no Cloudinary key in any answer", not any(SECRET in s or "fake-key-123" in s for s in SEEN))
check("10 the log has only method, route and code: no names or bodies", NAME not in log and "Evil" not in log
      and "boom" not in log and "Hanjan" not in log and "POST /api/clips/PP-002/places/1 200" in log and "error RuntimeError on GET" in log, log)
check("10 the server only listens on 127.0.0.1", server.server_address[0] == "127.0.0.1")
check("10 offline: no connection outside this computer", OUTSIDE == [], OUTSIDE)
check("10 no half-written (.part) file left", not list(WORK.rglob("*.part")))
check("10 data/ not touched", {q: q.stat().st_mtime_ns for q in (PIPE / "data").rglob("*") if q.is_file()} == DATA_BEFORE)

print(f"\n{sum(results)}/{len(results)} passed")
shutil.rmtree(WORK, ignore_errors=True)
sys.exit(0 if all(results) else 1)
