"""Offline checks for stage1_new_clip.py (fake network + fake clip store): new clip, duplicates, every kind of value, run twice."""
import contextlib
import copy
import email.message
import io
import json
import shutil
import sys
import tempfile
import urllib.error
from pathlib import Path

PIPE = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(PIPE))
import psycopg  # noqa: E402
import tvna.common as tc  # noqa: E402
import tvna.stages.stage1_new_clip as s1  # noqa: E402

WORK = Path(tempfile.mkdtemp(prefix="tvna-test-"))
MISSING = object()
VIDEO = "https://www.tiktok.com/@tester/video/7000000000000000001"

# Fake network: ROUTES maps a URL to where it redirects. Anything else = no connection. NET counts every call.
ROUTES, NET = {}, []
class FakeOpener:
    def open(self, request, timeout=None):
        NET.append(request.full_url)
        target = ROUTES.get(request.full_url)
        if target is None:
            raise urllib.error.URLError("offline")
        headers = email.message.Message()
        headers["Location"] = target
        raise urllib.error.HTTPError(request.full_url, 302, "Found", headers, None)
tc.urllib.request.build_opener = lambda *a: FakeOpener()
ROUTES["https://vt.tiktok.com/ZSshort1/"] = VIDEO + "?is_from_webapp=1"


# Fake database: the same calls stage 1 makes, in memory. find_by_video mirrors the SQL (clip_id order, first one).
class FakeStore:
    def __init__(self):
        self.clips = {}

    def find_by_video(self, video_id):
        for clip_id in sorted(self.clips):
            if (self.clips[clip_id].get("source") or {}).get("video_id") == video_id:
                return clip_id
        return None

    def save(self, clip):
        self.clips[clip["clip_id"]] = copy.deepcopy(clip)

    def snapshot(self):
        return copy.deepcopy(self.clips)


class FakeConn:
    autocommit = False

    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False


STORE = FakeStore()
s1.DbStore = lambda conn: STORE
s1.connect_db = lambda: FakeConn()

results = []
def check(name, cond, detail=""):
    results.append(cond)
    print(("PASS " if cond else "FAIL ") + name + ("" if cond else f"\n     {detail}"))


def run(*args):
    sys.argv = ["stage1_new_clip.py", *map(str, args)]
    out, code = io.StringIO(), 0
    NET.clear()
    with contextlib.redirect_stdout(out), contextlib.redirect_stderr(out):
        try:
            s1.main()
        except SystemExit as e:
            code = 0 if e.code is None else e.code if isinstance(e.code, int) else 1
            if not isinstance(e.code, int) and e.code is not None:
                out.write(str(e.code))
    return code, out.getvalue()


def created_clip(url):
    """The clip whose source.url matches (ids are uuids, so a created clip is found by its video)."""
    for clip in STORE.clips.values():
        if (clip.get("source") or {}).get("url") == url:
            return clip
    return {}


def other(name, video_id=MISSING, source=MISSING, duplicate_of=None):
    """A clip already in the store, with a value that is filled, null, "" or missing."""
    c = json.loads((PIPE / "templates/tvna_clip_template.json").read_text(encoding="utf-8"))
    c["clip_id"] = name
    if source == "drop":
        del c["source"]
    elif source is not MISSING:
        c["source"] = source
    elif video_id is not MISSING:
        c["source"]["video_id"] = video_id
    if duplicate_of:
        c["duplicate_of"] = duplicate_of
    STORE.save(c)


# 1. new clip
code, out = run(VIDEO + "?is_from_webapp=1&lang=en", "--posted-at", "2026-10-22")
c1 = created_clip(VIDEO)
cid1 = c1.get("clip_id", "")
check("1 full link -> new clip in the database (PP- + uuid), link cleaned, creator and posted_at saved, no network",
      code == 0 and bool(tc.CLIP_ID.fullmatch(cid1)) and c1["source"]["url"] == VIDEO
      and c1["source"]["creator"] == "@tester" and c1["source"]["posted_at"] == "2026-10-22" and not NET, out)
check('2 new clip has caption null (stage 2 fills it) and the template\'s other fields',
      "caption" in c1.get("source", {}) and c1["source"]["caption"] is None and c1.get("audio_file") is None, c1)
check("2b output: Created <id>, then Next with the id (no file path)",
      f"Created {cid1}" in out and f"Next: python -m tvna.stages.stage2_get_audio {cid1}" in out and ".json" not in out, out)

# R. the same video again: refused, nothing created, no network
before = STORE.snapshot()
for kind, link in [("same link", VIDEO), ("tracking parts", VIDEO + "?lang=km"), ("no www", VIDEO.replace("www.", ""))]:
    code, out = run(link)
    check(f"R {kind}: duplicate of {cid1}, nothing created or changed, no network",
          code == 1 and f"Duplicate: same video as {cid1}" in out and STORE.snapshot() == before and not NET, out)
code, out = run("https://vt.tiktok.com/ZSshort1/")
check("R short link to the same video: expanded (1 call to TikTok, no download), duplicate, nothing created",
      code == 1 and f"Duplicate: same video as {cid1}" in out and STORE.snapshot() == before
      and NET == ["https://vt.tiktok.com/ZSshort1/"], (out, NET))

# 3. other clips with every kind of value: video_id / source filled, null, "" or missing
STORE.clips.clear()
other("PP-002", video_id=None)
other("PP-003", video_id="")
other("PP-004")
other("PP-005", source=None)
other("PP-006", source="drop")
other("PP-011", video_id="7000000000000000011")
other("PP-012", video_id="7000000000000000012", duplicate_of="PP-011")
before = STORE.snapshot()
code, out = run("https://www.tiktok.com/@new/video/7000000000000000099")
c99 = created_clip("https://www.tiktok.com/@new/video/7000000000000000099")
check('3 video_id / source null, "" or missing in other clips: read fine; a new clip is created',
      code == 0 and bool(tc.CLIP_ID.fullmatch(c99.get("clip_id", ""))) and not NET, out)
check("3b other clips not changed",
      all(STORE.clips.get(clip_id) == clip for clip_id, clip in before.items()), out)
code, out = run("https://www.tiktok.com/@other/video/7000000000000000012")
check("3c a video already marked duplicate_of is a duplicate too, named by id (no folder suffix)",
      code == 1 and "same video as PP-012" in out and "duplicates/" not in out, out)

# 4. refused input: nothing created
before = STORE.snapshot()
for kind, args in [("not TikTok", ["https://www.youtube.com/watch?v=abc"]),
                   ("short link offline", ["https://vt.tiktok.com/ZSoffline/"]),
                   ("bad date", [VIDEO.replace("01", "77"), "--posted-at", "22-10-2026"])]:
    code, out = run(*args)
    check(f"4 {kind}: refused, nothing created", code != 0 and STORE.snapshot() == before, out)

def broken_db():
    raise psycopg.OperationalError("no connection")

s1.connect_db = broken_db
code, out = run(VIDEO.replace("01", "78"))
check("4b database down: says Database error, nothing created", code == 1
      and "Database error: no connection" in out and "Nothing created." in out and STORE.snapshot() == before, out)
s1.connect_db = lambda: FakeConn()

# 5. single link also saves the video id
check("5 single link: source.video_id saved", c1.get("source", {}).get("video_id") == "7000000000000000001", c1)

# F. --from-file: every link checked before any clip is created
FILES = WORK / "files"
FILES.mkdir()
A = "https://www.tiktok.com/@a/video/7100000000000000001"
B = "https://www.tiktok.com/@b/video/7100000000000000002"
OLD = "https://www.tiktok.com/@old/video/7100000000000000003"
DUP = "https://www.tiktok.com/@dup/video/7100000000000000004"
ROUTES["https://vt.tiktok.com/ZSnewB/"] = B + "?is_from_webapp=1"
ROUTES["https://vm.tiktok.com/ZSsameA/"] = A
STORE.clips.clear()
other("PP-001", video_id="7100000000000000003")
other("PP-002", video_id=None)
other("PP-003", video_id="")
other("PP-004")
other("PP-005", source=None)
other("PP-007", video_id="7100000000000000004", duplicate_of="PP-001")

def links_file(name, lines, bom=False, newline="\n"):
    path = FILES / name
    path.write_bytes(("\ufeff" if bom else "").encode() + newline.join(lines).encode("utf-8"))
    return path

LIST = links_file("links.txt", [
    "# links from Sokha, 2026-11-18",          # 1 comment
    "",                                         # 2 blank
    A + "?is_from_webapp=1&lang=en",            # 3 new
    "   ",                                      # 4 spaces only
    A.replace("www.", ""),                      # 5 same as line 3
    "https://vt.tiktok.com/ZSnewB/  cafe in BKK",  # 6 short link -> B, note after it
    "https://vm.tiktok.com/ZSsameA/",           # 7 short link -> A
    OLD + "?lang=km",                           # 8 already PP-001
    DUP,                                        # 9 already PP-007
    "https://www.youtube.com/watch?v=abc",      # 10 not TikTok
    "https://vt.tiktok.com/ZSoffline/",         # 11 short link, can't expand
    "PP-009",                                   # 12 not a link
], bom=True, newline="\r\n")

before = STORE.snapshot()
code, out = run("--from-file", LIST, "--check-only")
shorts = ["https://vt.tiktok.com/ZSnewB/", "https://vm.tiktok.com/ZSsameA/", "https://vt.tiktok.com/ZSoffline/"]
check("F1 --check-only: nothing created or changed; only short links ask TikTok",
      STORE.snapshot() == before and sorted(NET) == sorted(shorts), (out, NET))
check("F1 report: 2 new (lines 3, 6), 4 duplicates, 3 bad; BOM, CRLF, blank, spaces and # lines ignored",
      "12 links" not in out and "9 links" in out and "new videos, to create (2)" in out and "Fix the bad links in the file.\n" in out + "\n"
      and "line 3: " + A in out and "line 6: " + B in out
      and "duplicates, not created (4)" in out and "-> same video as line 3" in out and "line 5: " + A.replace("www.", "") in out
      and "line 7: https://vm.tiktok.com/ZSsameA/ -> same video as line 3" in out and "line 8: " + OLD + "?lang=km -> same video as PP-001\n" in out
      and "line 9: " + DUP + " -> same video as PP-007" in out
      and "bad links, not created (3)" in out and "line 10: https://www.youtube.com/watch?v=abc -> only TikTok" in out
      and "line 11: https://vt.tiktok.com/ZSoffline/ -> couldn't expand" in out and "line 12: PP-009 -> only TikTok" in out
      and "Run again without --check-only" in out and code == 1, out)

code, out = run("--from-file", LIST)
ca, cb = created_clip(A), created_clip(B)
cidA, cidB = ca.get("clip_id", ""), cb.get("clip_id", "")
new_ids = set(STORE.clips) - set(before)
check("F2 real run: only the 2 new videos created (fresh uuid ids), file order",
      new_ids == {cidA, cidB} and ca.get("source", {}).get("url") == A and cb.get("source", {}).get("url") == B, out)
check("F2 new clips: clean link, video_id, creator, posted_at null, collected_at today",
      ca["source"]["video_id"] == "7100000000000000001" and cb["source"]["video_id"] == "7100000000000000002"
      and ca["source"]["creator"] == "@a" and ca["source"]["posted_at"] is None
      and ca["source"]["collected_at"] == s1.date.today().isoformat() and bool(tc.CLIP_ID.fullmatch(cidA)), (ca, cb))
check("F2 report names the clips; Next lists both ids; other clips not changed; exit 1 for the bad links",
      f"line 3 -> {cidA}: " + A in out and f"line 6 -> {cidB}: " + B + " (expanded from https://vt.tiktok.com/ZSnewB/)" in out
      and "stage2_get_audio " in out and cidA in out.split("Next:")[-1] and cidB in out.split("Next:")[-1]
      and all(STORE.clips.get(clip_id) == clip for clip_id, clip in before.items()) and code == 1, out)

before = STORE.snapshot()
code, out = run("--from-file", LIST)
check("F3 run twice: 0 created, nothing changed, the 2 new ones are now duplicates; only short links ask TikTok",
      STORE.snapshot() == before and "new videos, created (0)" in out and "duplicates, not created (6)" in out
      and "line 3: " + A + f"?is_from_webapp=1&lang=en -> same video as {cidA}" in out
      and f"line 6: https://vt.tiktok.com/ZSnewB/ -> same video as {cidB}" in out
      and sorted(NET) == sorted(shorts) and "Next:" not in out, (out, NET))

GOOD = links_file("good.txt", ["https://www.tiktok.com/@c/video/7100000000000000010"])
code, out = run("--from-file", GOOD)
cc = created_clip("https://www.tiktok.com/@c/video/7100000000000000010")
check("F4 all links fine: exit 0, new clip created, no network",
      code == 0 and bool(tc.CLIP_ID.fullmatch(cc.get("clip_id", "")))
      and not NET and "Next: python -m tvna.stages.stage2_get_audio" in out, out)

before = STORE.snapshot()
for kind, path in [("empty file", links_file("empty.txt", [])),
                   ("only comments and blanks", links_file("comments.txt", ["# nothing yet", "", "  "])),
                   ("missing file", FILES / "nope.txt")]:
    code, out = run("--from-file", path)
    check(f"F5 {kind}: refused, nothing created", code == 1 and STORE.snapshot() == before, out)
bad_bytes = FILES / "latin1.txt"
bad_bytes.write_bytes(b"https://www.tiktok.com/@c/video/7100000000000000011 caf\xe9")
code, out = run("--from-file", bad_bytes)
check("F5 not UTF-8: refused, says the file, nothing created",
      code == 1 and "latin1.txt" in out and STORE.snapshot() == before, out)

for kind, args in [("link and --from-file", [A, "--from-file", GOOD]),
                   ("no link", []),
                   ("--posted-at with --from-file", ["--from-file", GOOD, "--posted-at", "2026-10-22"]),
                   ("--check-only with one link", ["https://www.tiktok.com/@c/video/7100000000000000012", "--check-only"])]:
    code, out = run(*args)
    check(f"F6 {kind}: usage error, nothing created", code == 2 and STORE.snapshot() == before and not NET, out)

print(f"\n{sum(results)}/{len(results)} passed")
shutil.rmtree(WORK, ignore_errors=True)
sys.exit(0 if all(results) else 1)
