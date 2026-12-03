"""Offline checks for the review page's Publish endpoints and the Photos page's place list:
GET /api/publish, POST /api/publish, GET /api/places/all, and the new HTML pages.
No internet (socket guard), temp data/ only, the website file under test is a temp file."""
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

OUTSIDE = []
real_connect = socket.socket.connect
def local_only(self, address):
    if isinstance(address, tuple) and address[0] not in ("127.0.0.1", "::1", "localhost"):
        OUTSIDE.append(address)
        raise OSError("test: no internet")
    return real_connect(self, address)
socket.socket.connect = local_only

import review_app as app  # noqa: E402

WORK = Path(tempfile.mkdtemp(prefix="tvna-publish-"))
CLIPS, PLACES, OUT = WORK / "clips", WORK / "places", WORK / "final_dataset.json"
CLIPS.mkdir()
PLACES.mkdir()

def write(path, data):
    path.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")

def place(place_id, name, photos):
    write(PLACES / f"{place_id}.json", {"place_id": place_id, "place_name": name, "area": "Prampi Makara",
                                       "google_maps_url": "https://maps.app.goo.gl/xyz", "photos": photos})

def clip(number, place_id, status="verified"):
    write(CLIPS / f"PP-{number}.json", {"clip_id": f"PP-{number}",
          "source": {"creator": "Titi", "url": "https://www.tiktok.com/@x/video/123",
                     "cover_url": "https://example.com/cover.jpg"},
          "fields": [{"place_name": "Beans", "verification_status": status, "place_id": place_id,
                      "speaker_opinion": "Good coffee"}]})

photo = {"url": "https://example.com/a.jpg", "source": "Google Maps", "credit": "Titi", "sha256": "abc"}
place("tvna_p_0001", "Beans Barley", [photo])
place("tvna_p_0002", "No Photos Yet", [])
clip(901, "tvna_p_0001")
clip(902, "tvna_p_0002")
before = b"[]"
OUT.write_bytes(before)

results = []
def check(name, cond, detail=""):
    results.append(bool(cond))
    print(("PASS " if cond else "FAIL ") + name + ("" if cond else f"\n     {detail}"))

LOG = io.StringIO()
sys.stderr = LOG
server = app.ReviewServer(0, CLIPS, PIPE / "data/reference/areas.json",
                          static_dir=PIPE / "review", places_dir=PLACES, output=OUT)
PORT = server.server_port
threading.Thread(target=server.serve_forever, daemon=True).start()
BASE = f"http://127.0.0.1:{PORT}"

def call(path, body=None, method=None):
    data = None if body is None else json.dumps(body).encode()
    head = {"Content-Type": "application/json"} if data is not None else {}
    req = urllib.request.Request(BASE + path, data=data, headers=head, method=method)
    try:
        with urllib.request.urlopen(req, timeout=10) as r:
            return r.status, r.read()
    except urllib.error.HTTPError as e:
        return e.code, e.read()

def api(path, body=None, method=None):
    status, raw = call(path, body, method)
    try:
        return status, json.loads(raw)
    except ValueError:
        return status, raw.decode("utf-8", "replace")

# 1. GET /api/publish: the counts shown on the Publish page
status, ans = api("/api/publish")
check("1 GET /api/publish: 200 with ready, held back, clip count and current file",
      status == 200 and ans["ready"] == 1 and ans["need_photos"] == 1 and ans["clips"] == 2
      and ans["current"] == 0 and ans["output"].endswith("final_dataset.json"), ans)

# 2. POST /api/publish: build the file, and running it twice changes nothing
status, ans = api("/api/publish", {})
check("2 POST /api/publish: 200, built, one place published",
      status == 200 and ans["built"] is True and ans["count"] == 1 and OUT.is_file(), ans)
data = json.loads(OUT.read_text(encoding="utf-8"))
check("2 the website file has the place with its photo", len(data) == 1 and data[0]["place_id"] == "tvna_p_0001"
      and data[0]["photos"][0]["credit"] == "Titi", data)
after = OUT.read_bytes()
status, ans2 = api("/api/publish", {})
check("2 second build: same answer, file unchanged", status == 200 and ans2 == ans and OUT.read_bytes() == after, ans2)
status, ans = api("/api/publish")
check("2 GET after build: current count is 1", status == 200 and ans["current"] == 1, ans)

# 3. Nothing verified: keep the old file instead of publishing []
for number in (901, 902):
    clip(number, "tvna_p_0001" if number == 901 else "tvna_p_0002", "needs_review")
status, ans = api("/api/publish", {})
check("3 nothing to publish: 200, built=False, old file kept",
      status == 200 and ans["built"] is False and ans["count"] == 0 and OUT.read_bytes() == after, ans)
clip(901, "tvna_p_0001")

# 4. Broken place file: a clear 422, not a vague 500
(PLACES / "tvna_p_0001.json").write_text('{"place_id": "tvna_p_0001", "photos": [],}', encoding="utf-8")
for path in ("/api/publish",):
    status, ans = api(path)
    check(f"4 GET {path} with a broken place file: 422 naming it",
          status == 422 and "tvna_p_0001.json" in str(ans), ans)
status, ans = api("/api/publish", {})
check("4 POST /api/publish with a broken place file: 422, file unchanged",
      status == 422 and "tvna_p_0001.json" in str(ans) and OUT.read_bytes() == after, ans)
place("tvna_p_0001", "Beans Barley", [photo])

# 5. GET /api/places/all: every place with its photo count, sorted by place_id
status, ans = api("/api/places/all")
check("5 GET /api/places/all: 200, both places, photo counts, sorted",
      status == 200 and [p["place_id"] for p in ans["places"]] == ["tvna_p_0001", "tvna_p_0002"]
      and [p["photos"] for p in ans["places"]] == [1, 0], ans)

# 6. The new pages are served with the modal and step scripts
for page, script in (("photos.html", "photo-window.js"), ("publish.html", "publish.js")):
    status, raw = call(f"/{page}")
    text = raw.decode("utf-8", "replace")
    check(f"6 /{page}: 200 with {script} and common.js",
          status == 200 and script in text and "common.js" in text, (status, text[:200]))

# 7. No clips: a clear 422, no build
for path in CLIPS.glob("*.json"):
    path.unlink()
status, ans = api("/api/publish", {})
check("7 POST /api/publish with no clips: 422, file unchanged",
      status == 422 and "no clip files" in str(ans) and OUT.read_bytes() == after, ans)

# 8. Offline
check("8 offline: no connection outside this computer", OUTSIDE == [], OUTSIDE)

server.shutdown()
server.server_close()
print(f"{sum(results)}/{len(results)} passed")
sys.exit(0 if all(results) else 1)
