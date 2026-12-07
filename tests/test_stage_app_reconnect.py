"""Offline checks that the review page survives a dropped database connection: a read is retried once on a new
connection, a save is not repeated (the person sees "try again"), the next request works, two requests that fail
together reconnect once, and with no way to reconnect the page still answers 503. No internet, no database."""
import io
import json
import sys
import tempfile
import threading
import urllib.error
import urllib.request
from pathlib import Path

import psycopg

PIPE = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(PIPE))
sys.path.insert(0, str(PIPE / "tests"))

import tvna.web.app as app  # noqa: E402
from fake_stores import FakeClipStore, FakeFinalStore, FakePlaceStore  # noqa: E402

results = []


def check(name, cond, detail=""):
    results.append(bool(cond))
    print(("PASS " if cond else "FAIL ") + name + ("" if cond else f"\n     {detail}"))


class Conn:
    """A stand-in connection: alive or dead, like a socket the network dropped."""
    def __init__(self, alive):
        self.alive, self.autocommit, self.closed = alive, False, False

    def close(self):
        self.closed = True


class Clips(FakeClipStore):
    def __init__(self, conn):
        super().__init__()
        self.conn = conn

    def all(self):
        if not self.conn.alive:
            raise psycopg.OperationalError("connection lost")
        return super().all()

    def get(self, clip_id):
        if not self.conn.alive:
            raise psycopg.OperationalError("connection lost")
        return super().get(clip_id)


class Places(FakePlaceStore):
    def __init__(self, conn):
        super().__init__()
        self.conn = conn


opened = []


def connect():
    opened.append(Conn(True))
    return opened[-1]


def start(clips, places, reconnect):
    server = app.ReviewServer(0, clips, places, PIPE / "data/reference/areas.json",
                              static_dir=Path(tempfile.mkdtemp()), connect=connect if reconnect else None,
                              final=FakeFinalStore())
    threading.Thread(target=server.serve_forever, daemon=True).start()
    return server


def call(server, path, body=None):
    data = None if body is None else json.dumps(body).encode()
    request = urllib.request.Request(f"http://127.0.0.1:{server.server_port}{path}", data=data,
                                     headers={"Content-Type": "application/json"} if data else {})
    try:
        with urllib.request.urlopen(request, timeout=10) as r:
            return r.status, json.loads(r.read())
    except urllib.error.HTTPError as e:
        return e.code, json.loads(e.read())


sys.stderr = io.StringIO()

# a dead connection: the read is retried on a new one and answers
dead = Conn(False)
clips, places = Clips(dead), Places(dead)
server = start(clips, places, True)
status, ans = call(server, "/api/clips")
check("a read after a drop answers 200 on a new connection", status == 200 and ans == {"clips": []}, (status, ans))
check("both stores got a new live connection, the old one is closed",
      clips.conn is not dead and places.conn is not dead and clips.conn.alive and places.conn.alive
      and clips.conn.autocommit and places.conn.autocommit and dead.closed and len(opened) == 2, opened)
status, ans = call(server, "/api/clips")
check("the next read uses the new connection (no second reconnect)", status == 200 and len(opened) == 2, (status, len(opened)))

# a save is not repeated: 503 once, then the next request works
dead = Conn(False)
clips, places = Clips(dead), Places(dead)
server = start(clips, places, True)
before = len(opened)
status, ans = call(server, "/api/clips/PP-001/places/1", {"version": "x", "changes": {}})
check("a save after a drop is not repeated: 503", status == 503 and "database" in ans["error"], (status, ans))
check("the failed save still reconnected, once", len(opened) == before + 2 and clips.conn.alive, len(opened) - before)
status, ans = call(server, "/api/clips")
check("the request after the failed save works", status == 200, (status, ans))

# the failing connection was already replaced by another request: no second reconnect
server = start(Clips(Conn(True)), Places(Conn(True)), True)
before = len(opened)
server.reconnect(Conn(False))
check("a stale failure does not replace a live connection", len(opened) == before, len(opened) - before)

# no way to reconnect: still a clean 503
server = start(Clips(Conn(False)), Places(Conn(False)), False)
status, ans = call(server, "/api/clips")
check("without a connect function a drop is a 503, not a crash", status == 503 and "database" in ans["error"], (status, ans))

# a database that is down for good: the reconnect itself fails, the answer is still 503
def broken():
    raise psycopg.OperationalError("down")
dead = Conn(False)
server = app.ReviewServer(0, Clips(dead), Places(dead), PIPE / "data/reference/areas.json",
                          static_dir=Path(tempfile.mkdtemp()), connect=broken, final=FakeFinalStore())
threading.Thread(target=server.serve_forever, daemon=True).start()
status, ans = call(server, "/api/clips")
check("a failed reconnect is a 503", status == 503, (status, ans))

# the second connect fails: neither store is swapped, the first new connection is closed, the next request retries
calls = []
def flaky():
    calls.append(1)
    if len(calls) == 2:
        raise psycopg.OperationalError("down")
    return connect()
dead = Conn(False)
clips, places = Clips(dead), Places(dead)
server = app.ReviewServer(0, clips, places, PIPE / "data/reference/areas.json",
                          static_dir=Path(tempfile.mkdtemp()), connect=flaky, final=FakeFinalStore())
threading.Thread(target=server.serve_forever, daemon=True).start()
status, ans = call(server, "/api/clips")
check("a half-failed reconnect swaps neither store and closes the new connection",
      status == 503 and clips.conn is dead and places.conn is dead and opened[-1].closed, (status, opened[-1].closed))
status, ans = call(server, "/api/clips")
check("the next request reconnects both stores",
      status == 200 and clips.conn is not dead and places.conn is not dead, (status, ans))

passed = sum(results)
print(f"\n{passed}/{len(results)} passed")
sys.exit(0 if passed == len(results) else 1)
