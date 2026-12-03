"""Offline checks for the Clean page's 'Prepare this clip' API (stages 2-4).
The stage scripts are replaced by a fake runner: no internet, no ffmpeg, no real data touched."""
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

WORK = Path(tempfile.mkdtemp(prefix="tvna-prepare-"))
CLIPS, PLACES, AUDIO, ANSWERS = (WORK / n for n in ("clips", "places", "audio", "answers"))
for folder in (CLIPS, PLACES, AUDIO, ANSWERS):
    folder.mkdir()
(CLIPS / "PP-901.json").write_text(json.dumps({"clip_id": "PP-901", "fields": None}), encoding="utf-8")
DATA_BEFORE = {p: p.stat().st_mtime_ns for p in (PIPE / "data").rglob("*") if p.is_file()}

results = []
def check(name, cond, detail=""):
    results.append(bool(cond))
    print(("PASS " if cond else "FAIL ") + name + ("" if cond else f"\n     {detail}"))

CALLS = []
BLOCK = threading.Event()

def fake_run_script(script, *args, timeout=None):
    CALLS.append((script, args))
    if script == "stage2_get_audio.py":
        BLOCK.wait(5)
    return subprocess.CompletedProcess([script], 0, f"done {script}\n", "")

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
    head = {"Content-Type": "application/json"} if data is not None else {}
    req = urllib.request.Request(BASE + path, data=data, headers=head,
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

# 1. One preparation runs stages 2, 3 and 4 on the clip; a second is refused while it runs
BLOCK.clear()
status, ans = call("/api/prepare", {"clip_id": "PP-901"})
check("1 POST /api/prepare: 200, started", status == 200 and ans["started"] and ans["clip_id"] == "PP-901", ans)
check("1 the run reached stage 2", wait_for(lambda: any(s == "stage2_get_audio.py" for s, _ in CALLS)))
status, ans = call("/api/prepare", {"clip_id": "PP-901"})
check("1 a second run while one is going: 409", status == 409, (status, ans))
BLOCK.set()
check("1 the first run finishes", wait_for(lambda: not app.PREPARE_STATE["running"]))
status, ans = call("/api/prepare")
check("1 GET /api/prepare: done, no error, output from every stage",
      status == 200 and ans["running"] is False and ans["error"] is None and len(ans["output"]) == 3, ans)
check("1 stages 2, 3, 4 in order, with the clip and the right folders",
      [s for s, _ in CALLS] == app.PREPARE_STEPS
      and all(any(str(x) == str(CLIPS / "PP-901.json") for x in a) for _, a in CALLS)
      and any(str(AUDIO) in str(a) for _, a in CALLS[:2])
      and str(ANSWERS) in str(CALLS[-1][1]), CALLS)

# 2. Bad input is refused before a run starts
before = len(CALLS)
for body in ({"clip_id": ""}, {"clip_id": "../../etc/passwd"}, {"clip_id": "PP-999"}, {"clip_id": 7}):
    status, ans = call("/api/prepare", body)
    check(f"2 bad prepare body {body}: error, no stage ran", status in (400, 404) and len(CALLS) == before,
          (status, ans))

# 3. No ffmpeg: a clear message instead of a run that fails at stage 2
app.shutil.which = lambda name: None
status, ans = call("/api/prepare", {"clip_id": "PP-901"})
check("3 no ffmpeg: 422 naming it, no stage ran", status == 422 and "ffmpeg" in str(ans) and len(CALLS) == before,
      (status, ans))

# 4. Data untouched
check("4 the real data/ folder was not touched",
      DATA_BEFORE == {p: p.stat().st_mtime_ns for p in (PIPE / "data").rglob("*") if p.is_file()})

server.shutdown()
server.server_close()
print(f"{sum(results)}/{len(results)} passed")
sys.exit(0 if all(results) else 1)
