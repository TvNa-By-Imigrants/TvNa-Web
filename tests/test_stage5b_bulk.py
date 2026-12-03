"""Offline checks for the Bulk links page: text-file stage 1 and batch preparation.
Stage scripts are replaced by a fake runner: no internet, no ffmpeg, no real data touched."""
import io
import json
import subprocess
import sys
import tempfile
import threading
import time
import urllib.error
import urllib.request
from pathlib import Path

PIPE = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(PIPE))

import review_app as app  # noqa: E402

WORK = Path(tempfile.mkdtemp(prefix="tvna-bulk-"))
CLIPS, PLACES, AUDIO, ANSWERS = (WORK / n for n in ("clips", "places", "audio", "answers"))
for folder in (CLIPS, PLACES, AUDIO, ANSWERS):
    folder.mkdir()
for n in (901, 902):
    (CLIPS / f"PP-{n}.json").write_text(json.dumps({"clip_id": f"PP-{n}", "fields": None}), encoding="utf-8")
DATA_BEFORE = {p: p.stat().st_mtime_ns for p in (PIPE / "data").rglob("*") if p.is_file()}

results = []
def check(name, cond, detail=""):
    results.append(bool(cond))
    print(("PASS " if cond else "FAIL ") + name + ("" if cond else f"\n     {detail}"))

CALLS = []

def fake_run_script(script, *args, timeout=None):
    CALLS.append((script, args))
    return subprocess.CompletedProcess([script], 0,
                                       "line 1 -> PP-903: https://x\nline 2 -> PP-904: https://y\n", "")

app.run_script = fake_run_script
app.shutil.which = lambda name: "/usr/bin/ffmpeg"

LOG = io.StringIO()
sys.stderr = LOG
server = app.ReviewServer(0, CLIPS, PIPE / "data/reference/areas.json", static_dir=PIPE / "review",
                          places_dir=PLACES, audio_dir=AUDIO, answers_dir=ANSWERS)
PORT = server.server_port
threading.Thread(target=server.serve_forever, daemon=True).start()
BASE = f"http://127.0.0.1:{PORT}"

def call(path, body=None):
    data = None if body is None else json.dumps(body).encode()
    req = urllib.request.Request(BASE + path, data=data, headers={"Content-Type": "application/json"} if data else {},
                                 method="POST" if data is not None else "GET")
    try:
        with urllib.request.urlopen(req, timeout=10) as r:
            return r.status, json.loads(r.read())
    except urllib.error.HTTPError as e:
        return e.code, json.loads(e.read())

def wait_for(test, seconds=5):
    end = time.monotonic() + seconds
    while time.monotonic() < end:
        if test():
            return True
        time.sleep(0.02)
    return False

TEXT = "# my links\nhttps://www.tiktok.com/@a/video/111\n\nhttps://vt.tiktok.com/xyz/ note here\n"

# 1. Check previews without creating
status, ans = call("/api/bulk", {"text": TEXT, "action": "check"})
script, args = CALLS[-1]
check("1 check: 200, 2 links counted, --check-only passed, no clips created",
      status == 200 and ans["links"] == 2 and "--check-only" in args and script == "stage1_new_clip.py", ans)

# 2. Create returns the new clip ids and leaves out --check-only
status, ans = call("/api/bulk", {"text": TEXT, "action": "create"})
script, args = CALLS[-1]
check("2 create: 200, new ids, no --check-only, clips dir passed",
      status == 200 and ans["clip_ids"] == ["PP-903", "PP-904"] and "--check-only" not in args
      and str(CLIPS) in args, ans)

# 3. Bad files are refused before a stage runs
before = len(CALLS)
for body in ({"text": "", "action": "check"}, {"text": "\n# only a comment\n", "action": "check"},
             {"text": "https://x\n" * 201, "action": "create"}, {"text": "https://x", "action": "wrong"},
             {"text": ["a"], "action": "check"}):
    status, ans = call("/api/bulk", body)
    check(f"3 bad bulk body {str(body)[:50]}: 400, no stage ran", status == 400 and len(CALLS) == before,
          (status, ans))

# 4. Batch prepare: one run of each stage, all selected clip paths
before = len(CALLS)
status, ans = call("/api/prepare", {"clip_ids": ["PP-901", "PP-902"]})
check("4 POST /api/prepare batch: 200, started", status == 200 and ans["clips"] == ["PP-901", "PP-902"], ans)
check("4 batch finishes", wait_for(lambda: not app.PREPARE_STATE["running"]))
seen = CALLS[before:]
check("4 stages 2, 3, 4 once each, with both clips",
      [s for s, _ in seen] == app.PREPARE_STEPS
      and all(all(any(str(x) == str(CLIPS / f"PP-{n}.json") for x in a) for n in (901, 902)) for _, a in seen),
      seen)

# 5. Clean's single-clip form still works
before = len(CALLS)
status, ans = call("/api/prepare", {"clip_id": "PP-901"})
check("5 single clip_id still accepted", status == 200 and ans["clips"] == ["PP-901"], ans)
check("5 single run finishes", wait_for(lambda: not app.PREPARE_STATE["running"]))

# 6. The page is served
req = urllib.request.Request(BASE + "/bulk.html")
with urllib.request.urlopen(req, timeout=10) as r:
    status, text = r.status, r.read().decode("utf-8", "replace")
check("6 /bulk.html: 200 with bulk.js and common.js", status == 200 and "bulk.js" in text and "common.js" in text,
      (status, text[:200]))

# 7. Data untouched
check("7 the real data/ folder was not touched",
      DATA_BEFORE == {p: p.stat().st_mtime_ns for p in (PIPE / "data").rglob("*") if p.is_file()})

server.shutdown()
server.server_close()
print(f"{sum(results)}/{len(results)} passed")
sys.exit(0 if all(results) else 1)
