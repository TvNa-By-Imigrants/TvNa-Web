"""Offline checks that the review page keeps the places and published rows for a short time, and that any save
through the page clears them. No internet, no database."""
import json
import sys
import tempfile
import threading
import urllib.request
from pathlib import Path

PIPE = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(PIPE))
sys.path.insert(0, str(PIPE / "tests"))

import tvna.web.app as app  # noqa: E402
from fake_stores import FakeClipStore, FakeFinalStore, FakePlaceStore  # noqa: E402

results = []


def check(name, cond, detail=""):
    results.append(bool(cond))
    print(("PASS " if cond else "FAIL ") + name + ("" if cond else f"\n     {detail}"))


class CountingPlaces(FakePlaceStore):
    reads = 0

    def all(self):
        CountingPlaces.reads += 1
        return super().all()


static = Path(tempfile.mkdtemp()) / "s"
static.mkdir()
(static / "index.html").write_text("x", encoding="utf-8")
places = CountingPlaces()
server = app.ReviewServer(0, FakeClipStore(), places, PIPE / "data/reference/areas.json", static_dir=static,
                          final=FakeFinalStore(), cache_seconds=60)
threading.Thread(target=server.serve_forever, daemon=True).start()
BASE = f"http://127.0.0.1:{server.server_port}"


def call(path, body=None):
    data = None if body is None else json.dumps(body).encode()
    head = {"Content-Type": "application/json"} if data is not None else {}
    try:
        with urllib.request.urlopen(urllib.request.Request(BASE + path, data=data, headers=head), timeout=10) as r:
            return r.status
    except urllib.error.HTTPError as e:
        return e.code


call("/api/places?q=cafe")
call("/api/places?q=cafe")
check("A1 two searches read the places once", CountingPlaces.reads == 1, CountingPlaces.reads)
call("/api/clips/PP-001/places/1", {"version": "x", "changes": {}})  # a save (it fails: no such clip), still clears
call("/api/places?q=cafe")
check("A2 a save through the page clears the cache: next search reads again", CountingPlaces.reads == 2, CountingPlaces.reads)
server.cache_seconds = 0
call("/api/places?q=cafe")
call("/api/places?q=cafe")
check("A3 cache_seconds=0: every search reads the places", CountingPlaces.reads == 4, CountingPlaces.reads)
server.shutdown()

print(f"\n{sum(results)}/{len(results)} passed")
sys.exit(0 if all(results) else 1)
