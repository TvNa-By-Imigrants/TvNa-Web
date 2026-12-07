"""Offline checks for the review page's photo routes:
GET /api/places/<place_id>/photos, POST /api/places/<place_id>/photos (URL and base64),
POST /api/places/<place_id>/photos/<number>/move, POST /api/places/<place_id>/photos/<number>/remove.
No internet (socket guard), local Cloudinary and photo server mocks, data/ is never touched."""
import base64
import http.server
import io
import json
import os
import shutil
import socket
import subprocess
import sys
import tempfile
import threading
import urllib.error
import urllib.request
from email import policy
from email.parser import BytesParser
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
import tvna.review as tr  # noqa: E402
from fake_stores import FakeClipStore, FakeFinalStore, FakePlaceStore  # noqa: E402
from tvna.common import load_areas  # noqa: E402

WORK = Path(tempfile.mkdtemp(prefix="tvna-test-"))
STATIC, MEDIA = WORK / "review", WORK / "media"
CLIPS, PLACES = FakeClipStore(), FakePlaceStore()
STATIC.mkdir()
MEDIA.mkdir()
(STATIC / "index.html").write_text("<!doctype html><title>TvNa review</title>", encoding="utf-8")
AREAS = load_areas(PIPE / "data/reference/areas.json")
DATA_BEFORE = {p: p.stat().st_mtime_ns for p in (PIPE / "data").rglob("*") if p.is_file()}

results = []
def check(name, cond, detail=""):
    results.append(bool(cond))
    print(("PASS " if cond else "FAIL ") + name + ("" if cond else f"\n     {detail}"))


def ff(*args):
    subprocess.run(["ffmpeg", "-nostdin", "-hide_banner", "-loglevel", "error", "-y", *args], check=True)

def picture(name, size, color):
    ff("-f", "lavfi", "-i", f"color=c={color}:s={size}", "-frames:v", "1", str(MEDIA / name))
    return MEDIA / name

PIC_A = picture("a.jpg", "800x800", "blue")
PIC_B = picture("b.jpg", "800x800", "green")
PIC_SMALL = picture("small.jpg", "400x400", "red")

class FakeWeb(http.server.BaseHTTPRequestHandler):
    def do_GET(self):
        if self.path == "/photo.jpg":
            body = PIC_A.read_bytes()
            self.send_response(200)
            self.send_header("Content-Type", "image/jpeg")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)
        else:
            self.send_error(404)
    def log_message(self, *a):
        pass

web_server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), FakeWeb)
threading.Thread(target=web_server.serve_forever, daemon=True).start()
WEB_PORT = web_server.server_port
PHOTO_URL = f"http://127.0.0.1:{WEB_PORT}/photo.jpg"

SECRET = "s3cr3t-never-print"
class FakeCloud(http.server.BaseHTTPRequestHandler):
    uploads = []
    def do_POST(self):
        body = self.rfile.read(int(self.headers["Content-Length"]))
        msg = BytesParser(policy=policy.default).parsebytes(
            b"Content-Type: " + self.headers["Content-Type"].encode() + b"\r\n\r\n" + body)
        fields = {p.get_param("name", header="content-disposition"): p.get_payload(decode=True) for p in msg.iter_parts()}
        FakeCloud.uploads.append({"auth": self.headers.get("Authorization"), "fields": fields})
        answer = {"secure_url": "https://res.cloudinary.com/fake-cloud/image/upload/v1234/" + fields["public_id"].decode() + ".jpg"}
        data = json.dumps(answer).encode()
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)
    def log_message(self, *a):
        pass

cloud_server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), FakeCloud)
threading.Thread(target=cloud_server.serve_forever, daemon=True).start()
CLOUD_PORT = cloud_server.server_port

os.environ["CLOUDINARY_CLOUD_NAME"] = "fake-cloud"
os.environ["CLOUDINARY_API_KEY"] = "fake-key-123"
os.environ["CLOUDINARY_API_SECRET"] = SECRET
import tvna.common as tc
tc.CLOUDINARY_API = f"http://127.0.0.1:{CLOUD_PORT}/v1_1"

def place_entry(place_id, name, aliases=(), maps=None, area="Chamkar Mon", photos=None):
    entry = {"place_id": place_id, "place_name": name, "aliases": list(aliases), "area": area,
             "google_maps_url": maps, "photos": photos if photos is not None else []}
    PLACES.save(entry)

place_entry("tvna_p_0001", "Hanjan Coffee", ["Hanjan"], maps="https://maps.app.goo.gl/xyz")

LOG = io.StringIO()
sys.stderr = LOG
server = app.ReviewServer(0, CLIPS, PLACES, PIPE / "data/reference/areas.json", static_dir=STATIC,
                          final=FakeFinalStore())
PORT = server.server_port
threading.Thread(target=server.serve_forever, daemon=True).start()
BASE = f"http://127.0.0.1:{PORT}"

def call(path, body=None, method=None):
    data = None if body is None else json.dumps(body).encode()
    head = {"Content-Type": "application/json"} if data is not None else {}
    req = urllib.request.Request(BASE + path, data=data, headers=head, method=method)
    try:
        with urllib.request.urlopen(req, timeout=10) as r:
            return r.status, json.loads(r.read())
    except urllib.error.HTTPError as e:
        return e.code, json.loads(e.read())

# 1. GET /api/places/<place_id>/photos
s, res = call("/api/places/tvna_p_0001/photos")
check("1 GET photos: 200 with empty photos list", s == 200 and res["count"] == 0 and res["photos"] == [])
check("1 GET photos: contains place_name and max", res["place_name"] == "Hanjan Coffee" and res["max"] == 5)

s, res = call("/api/places/tvna_p_9999/photos")
check("1 GET photos bad place: 404", s == 404)

s, res = call("/api/places/bad_id/photos")
check("1 GET photos invalid id: 404", s == 404)

# 2. POST /api/places/<place_id>/photos via URL
s, res = call("/api/places/tvna_p_0001/photos", {
    "url": PHOTO_URL,
    "source": "Google Maps",
    "credit": "Dara"
})
check("2 POST photo by URL: 200 saved", s == 200 and res.get("saved") is True and res.get("count") == 1, (s, res))
check("2 POST photo by URL: entry has Cloudinary url", "res.cloudinary.com" in res["entry"]["url"])

# 3. POST duplicate photo refused
s, res = call("/api/places/tvna_p_0001/photos", {
    "url": PHOTO_URL,
    "source": "Google Maps",
    "credit": "Dara"
})
check("3 POST duplicate photo: 400", s == 400 and "already" in res["error"])

# 4. POST photo via base64 data
b64 = base64.b64encode(PIC_B.read_bytes()).decode("ascii")
data_url = f"data:image/jpeg;base64,{b64}"
s, res = call("/api/places/tvna_p_0001/photos", {
    "data": data_url,
    "source": "Own photo",
    "credit": "Viseth"
})
check("4 POST photo by base64: 200 saved, count is now 2", s == 200 and res["count"] == 2)
check("4 POST photo by base64: second photo source is Own photo", res["photos"][1]["source"] == "Own photo")

# 5. POST validation checks
s, res = call("/api/places/tvna_p_0001/photos", {"source": "Google Maps"})
check("5 POST without credit: 400", s == 400 and "credit" in res["error"].lower())

s, res = call("/api/places/tvna_p_0001/photos", {"credit": "Someone"})
check("5 POST without url/data: 400", s == 400)

s, res = call("/api/places/tvna_p_0001/photos", {"url": "not-a-url", "credit": "Someone"})
check("5 POST invalid url: 400", s == 400)

for bad in ["badbase64!!!", "data:image/jpeg;base64,/9j/4AA*QSkZJRg==", "data:image/jpeg;base64,abc"]:
    s, res = call("/api/places/tvna_p_0001/photos", {"data": bad, "credit": "Someone"})
    check(f"5 POST bad base64 {bad[-12:]!r}: 400, says the image data is broken",
          s == 400 and res.get("error") == tr.text("api.bad_image_data"), res)

# 6. POST move photo
s, res = call("/api/places/tvna_p_0001/photos/2/move", {"to": 1})
check("6 POST move photo 2 to 1: 200", s == 200 and res["photos"][0]["source"] == "Own photo")

s, res = call("/api/places/tvna_p_0001/photos/1/move", {"to": "bad"})
check("6 POST move invalid target: 400", s == 400)

s, res = call("/api/places/tvna_p_0001/photos/9/move", {"to": 1})
check("6 POST move non-existent photo: 400", s == 400)

# 7. POST remove photo
s, res = call("/api/places/tvna_p_0001/photos/2/remove", {})
check("7 POST remove photo 2: 200, count is 1", s == 200 and res["count"] == 1)

s, res = call("/api/places/tvna_p_0001/photos/9/remove", {})
check("7 POST remove non-existent photo: 400", s == 400)

# 7b. the photos live in the place store, and someone else's save meanwhile is a 409
check("7b the photo is saved on the place in the store", len(PLACES.get("tvna_p_0001")["photos"]) == 1
      and "res.cloudinary.com" in PLACES.get("tvna_p_0001")["photos"][0]["url"], PLACES.get("tvna_p_0001"))
s, res = call("/api/places/tvna_p_9999/photos/1/remove", {})
check("7b remove on a place that is not in the store: 404", s == 404 and "in the database" in res["error"], (s, res))
real_get = PLACES.get
seen = []
def changing_get(place_id):
    place = real_get(place_id)
    seen.append(place_id)
    if len(seen) == 3:   # the check, the read, then the re-read just before the save: someone else changed the photos
        place["photos"] = []
    return place
PLACES.get = changing_get
s, res = call("/api/places/tvna_p_0001/photos/1/remove", {})
PLACES.get = real_get
check("7b photos changed meanwhile: 409 and nothing saved", s == 409 and "changed" in res["error"]
      and len(PLACES.get("tvna_p_0001")["photos"]) == 1, (s, res))

# 8. Check data untouched and clean shutdown
server.shutdown()
server.server_close()
cloud_server.shutdown()
cloud_server.server_close()
web_server.shutdown()
web_server.server_close()

shutil.rmtree(WORK, ignore_errors=True)
DATA_AFTER = {p: p.stat().st_mtime_ns for p in (PIPE / "data").rglob("*") if p.is_file()}
check("8 data/ is never touched", DATA_BEFORE == DATA_AFTER)
check("8 no outside connections", not OUTSIDE, OUTSIDE)

print(f"\n{sum(results)}/{len(results)} passed")
if not all(results):
    sys.exit(1)
