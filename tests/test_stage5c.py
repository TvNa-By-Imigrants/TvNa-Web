"""Offline checks for the name/Maps helpers, stage 1's short links and stage5c_match_places.py (fake network, fake stores)."""
import contextlib
import copy
import email.message
import hashlib
import io
import json
import shutil
import sys
import tempfile
import urllib.error
from pathlib import Path

import psycopg

PIPE = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(PIPE))
import tvna.common as tc  # noqa: E402
import tvna.stages.stage1_new_clip as s1  # noqa: E402
import tvna.db.store as db_store  # noqa: E402
import tvna.stages.stage5c_match_places as s5c  # noqa: E402
from tvna import matching  # noqa: E402

WORK = Path(tempfile.mkdtemp(prefix="tvna-test-"))

# Fake network: ROUTES maps a URL to where it redirects. Anything else = no connection.
ROUTES = {}
class FakeOpener:
    def open(self, request, timeout=None):
        target = ROUTES.get(request.full_url)
        if isinstance(target, BaseException):
            raise target
        if target is None:
            raise urllib.error.URLError("offline")
        headers = email.message.Message()
        headers["Location"] = target
        raise urllib.error.HTTPError(request.full_url, 302, "Found", headers, None)
tc.urllib.request.build_opener = lambda *a: FakeOpener()

results = []
def check(name, cond, detail=""):
    results.append(cond)
    print(("PASS " if cond else "FAIL ") + name + ("" if cond else f"\n     {detail}"))

def load(p):
    return json.loads(Path(p).read_text(encoding="utf-8"))

# ---------- helpers ----------
k = tc.name_key
check("key: capitals, spaces, punctuation ignored", k("Tea-Kingdom") == k("tea kingdom") == "teakingdom")
check("key: & = and, é = e", k("Coffee & Eatery") == k("Coffee and Eatery") and k("Café Amazon") == k("Cafe Amazon"))
check("key: Khmer vowel signs and coeng kept", k("ហាងម្ហូបកូរ៉េ") != k("ហងមហបករ") and "្" in k("ហាងម្ហូបកូរ៉េ")
      and k("ហាង") != k("ហង"), k("ហាងម្ហូបកូរ៉េ"))
check("key: Khmer zero-width space and space ignored", k("ហាង\u200bម្ហូប") == k("ហាង ម្ហូប") == k("ហាងម្ហូប"))
check("key: ឲ = ឱ", k("ឲ្យ") == k("ឱ្យ"))
check("score: Hanjang vs Han-Jan Coffee & Eatery = 97 (rounded down)",
      tc.name_score("Hanjang Coffee & Eatery", "Han-Jan Coffee & Eatery") == 97)
check("score: 94.7 is not rounded up to 95", tc.name_score("Sunrise Coffee House A", "Sunrise Coffee House B") == 94)
check("has_khmer", tc.has_khmer("ហាង cafe") and not tc.has_khmer("Tea Kingdom"))

FID = "0x3109513dc76a6be3:0xeac5420f72706db0"
LONG = f"https://www.google.com/maps/place/X/@11.55,104.92,17z/data=!3m1!4b1!4m6!3m5!1s{FID}!8m2!3d11.5!4d104.9?entry=ttu"
LONG2 = f"https://www.google.com/maps/place/Y/@11.56,104.93,15z/data=!4m6!3m5!1s{FID}!8m2?entry=ttu&g_ep=abc"
ROUTES["https://maps.app.goo.gl/abc123"] = LONG
ROUTES["https://maps.app.goo.gl/hop1"] = "https://maps.app.goo.gl/hop2"
ROUTES["https://maps.app.goo.gl/hop2"] = LONG2
check("maps_key: two long links to one place (different zoom/tracking) -> same key",
      tc.maps_key(LONG) == tc.maps_key(LONG2) == f"fid:{FID}")
check("maps_key: short Share link followed (also 2 hops)",
      tc.maps_key("https://maps.app.goo.gl/abc123") == tc.maps_key("https://maps.app.goo.gl/hop1") == f"fid:{FID}")
check("maps_key: query_place_id / cid / ftid links",
      tc.maps_key("https://www.google.com/maps/search/?api=1&query=x&query_place_id=ChIJabc") == "query_place_id:ChIJabc"
      and tc.maps_key("https://maps.google.com/?cid=123") == "cid:123"
      and tc.maps_key(f"https://maps.google.com/?ftid={FID}") == f"fid:{FID}")
check("maps_key: no link -> None", tc.maps_key(None) is None and tc.maps_key("  ") is None)
REAL_SHARE_TARGET = ("https://www.google.com/maps/place/STANN/@11.5771044,104.9003707,17z/data=!4m7!3m6!1s0x3109510038c45ec5"
                     ":0x740dc520910498b6!8m2!3d11.577097!4d104.9029129!15sCgVzdGFubloHIgVzdGFubpIBCm5pZ2h0X2NsdWI")
REAL_SEARCH_RESULT = ("https://www.google.com/maps/place/STANN/data=!4m7!3m6!1s0x3109510038c45ec5:0x740dc520910498b6"
                      "!8m2!3d11.577097!4d104.9029129!16s")
check("maps_key: real Share-link target and real search result for STANN -> same key (2026-11-16)",
      tc.maps_key(REAL_SHARE_TARGET) == tc.maps_key(REAL_SEARCH_RESULT) == "fid:0x3109510038c45ec5:0x740dc520910498b6")
for url, want in [("https://maps.app.goo.gl/offline", "no connection"),
                  ("https://www.google.com/maps/@11.55,104.92,15z", "no place code")]:
    try:
        tc.maps_key(url)
        check(f"maps_key error: {want}", False, "no error")
    except ValueError as e:
        check(f"maps_key error: {want}", want in str(e), str(e))

# ---------- stage 1 still expands short TikTok links (same messages) ----------
ROUTES["https://vt.tiktok.com/ZSabc/"] = "https://www.tiktok.com/@tester/video/7651894070515731733?is_from_webapp=1"
check("stage 1 short link: followed to the video", s1.follow_redirects(
      "https://vt.tiktok.com/ZSabc/", s1.TIKTOK_VIDEO_URL, "TikTok", "video").startswith("https://www.tiktok.com/@tester/video/"))
ROUTES["https://vt.tiktok.com/ZSloop/"] = "https://vt.tiktok.com/ZSloop/"
try:
    s1.follow_redirects("https://vt.tiktok.com/ZSloop/", s1.TIKTOK_VIDEO_URL, "TikTok", "video")
    check("stage 1 redirect loop: stops", False)
except ValueError as e:
    check("stage 1 redirect loop: stops with the old message", str(e) == "too many redirects, no video link found", str(e))

# ---------- stage 5c ----------
# Fake stores: the clips and places live in two dicts; the transaction is a snapshot that is put back on an error.
CLIPS_DB, PLACES_DB, LOG = {}, {}, []
FAIL = {"clip": None, "read": False}

class FakeCursor:
    def __enter__(self):
        return self
    def __exit__(self, *a):
        return False

class FakeConn:
    autocommit = False
    opened = 0
    def __enter__(self):
        return self
    def __exit__(self, *a):
        return False
    @contextlib.contextmanager
    def transaction(self):
        FakeConn.opened += 1
        before = copy.deepcopy((CLIPS_DB, PLACES_DB))
        try:
            yield
        except BaseException:
            CLIPS_DB.clear(); CLIPS_DB.update(before[0])
            PLACES_DB.clear(); PLACES_DB.update(before[1])
            raise
    def cursor(self):
        return FakeCursor()

CONN = FakeConn()

class FakeClipStore:
    conn = CONN
    def get(self, clip_id):
        return copy.deepcopy(CLIPS_DB.get(clip_id))
    def get_for_edit(self, clip_id):
        return self.get(clip_id)
    def all(self):
        if FAIL["read"]:
            raise psycopg.OperationalError("database down")
        return [copy.deepcopy(c) for _, c in sorted(CLIPS_DB.items())]
    all_for_edit = all

class FakePlaceStore:
    conn = CONN
    def all(self):
        return [copy.deepcopy(p) for _, p in sorted(PLACES_DB.items())]

def fake_write_place(cur, place):
    LOG.append(("place", place["place_id"]))
    PLACES_DB[place["place_id"]] = copy.deepcopy(place)

def fake_write_field_changes(cur, clip_id, changes):
    LOG.append(("clip", clip_id))
    if FAIL["clip"] == clip_id:
        raise psycopg.OperationalError("write failed")
    for position, values in changes.items():
        CLIPS_DB[clip_id]["fields"][position].update(copy.deepcopy(values))

@contextlib.contextmanager
def fake_clip_store(connect):
    yield FakeClipStore()

matching.write_place, matching.write_field_changes, s5c.clip_store = fake_write_place, fake_write_field_changes, fake_clip_store
s5c.PlaceStore = lambda conn: FakePlaceStore()
s5c.connect_db = lambda: CONN

def maps(name):
    """A made-up full Google Maps link with its own place code, one per name."""
    code = hashlib.sha256(name.encode()).hexdigest()
    return f"https://www.google.com/maps/place/x/data=!4m6!3m5!1s0x{code[:12]}:0x{code[12:20]}!8m2"

def clip(name, *places):
    """Put a clip in the fake store; returns its id."""
    c = json.loads((PIPE / "templates/tvna_clip_template.json").read_text())
    c["clip_id"] = name
    c["fields"] = [dict(place_id=None, place_name=None, place_name_alt=[], area=None, google_maps_url=None,
                        verification_status="verified") | p for p in places]
    CLIPS_DB[name] = c
    return name

def run(*clips):
    sys.argv = ["stage5c_match_places.py", *clips]
    out = io.StringIO()
    with contextlib.redirect_stdout(out):
        try:
            s5c.main()
        except SystemExit as e:  # sys.exit("message")
            out.write(str(e.code))
    return out.getvalue()

def pid(p, i=0):
    return CLIPS_DB[p]["fields"][i]["place_id"]

def entry(place_id):
    return copy.deepcopy(PLACES_DB[place_id])

def put(e):
    PLACES_DB[e["place_id"]] = copy.deepcopy(e)

def snap():
    """Every place in the fake store."""
    return copy.deepcopy(PLACES_DB)

def saved(p):
    """The clip as saved in the fake store."""
    return copy.deepcopy(CLIPS_DB[p])

def set_clip(p, i, **changes):
    CLIPS_DB[p]["fields"][i].update(changes)

def set_entry_area(place_id, value):
    PLACES_DB[place_id]["area"] = value

a = clip("PP-002", dict(place_name="Hanjang Coffee & Eatery", area="Chamkar Mon", google_maps_url=maps("Hanjang")))
b = clip("PP-003", dict(place_name="ALWAYS selfie booth", google_maps_url=maps("ALWAYS")))
out = run(a, b)
HJ, AL = pid(a), pid(b)
check("1 no places yet: 2 new places (fresh ids), saved, Next stage 6 (no git)",
      bool(tc.PLACE_ID.fullmatch(HJ)) and bool(tc.PLACE_ID.fullmatch(AL)) and HJ != AL
      and sorted(snap()) == sorted([HJ, AL])
      and "new (2):" in out and "Next: python -m tvna.stages.stage6_build_final_dataset" in out and "data/clips" not in out.split("Next:")[1]
      and "git" not in out.split("Next:")[1], out)
template = json.loads((PIPE / "templates/tvna_places_template.json").read_text())
check("1 a new place has the template's keys, in order, and photos []",
      list(entry(HJ)) == list(template) and entry(HJ)["photos"] == [], entry(HJ))

c = clip("PP-010", dict(place_name="Han-Jan Coffee & Eatery", area="Daun Penh"))
out = run(c)
check("2 fuzzy 97%: matched, new spelling saved as alias; a different district is reported, the first kept",
      pid(c) == HJ
      and 'fuzzy 97% like "Hanjang Coffee & Eatery"' in out and "Han-Jan Coffee & Eatery" in entry(HJ)["aliases"]
      and entry(HJ)["area"] == "Chamkar Mon"
      and 'another district "Daun Penh", the place file keeps "Chamkar Mon" (branches: Capstone 2)' in out, out)

c2 = clip("PP-011", dict(place_name="han-jan coffee and eatery"))
out = run(c2)
check("3 same spelling next time: exact match (no fuzzy)", pid(c2) == HJ and "fuzzy" not in out, out)

d = clip("PP-012", dict(place_name="Luv selfie booth"))
out = run(d)
check("4 'Luv' vs 'ALWAYS' (77%): unclear, place_id null, team told what to do", pid(d) is None
      and f'maybe {AL} "ALWAYS selfie booth" (77%)' in out and "(left null)" in out
      and 'or "new" if not' in out, out)

set_clip(d, 0, place_id=AL)
out = run(d)
check("5 team wrote the place_id: name saved as alias", "has a place_id; new aliases: Luv selfie booth" in out
      and "Luv selfie booth" in entry(AL)["aliases"], out)
out = run(d)
check("5 run again: nothing new, just skipped", "skipped (1)" in out and "matched (0)" in out, out)
e = clip("PP-013", dict(place_name="LUV Selfie-Booth"))
out = run(e)
check("5 the next clip with that name: exact match", pid(e) == AL, out)

brown = clip("PP-014", dict(place_name="Brown Coffee", google_maps_url=maps("Brown")))
run(brown)
BR = pid(brown)
f = clip("PP-015", dict(place_name="Brew Coffee", google_maps_url=maps("Brew")))
out = run(f)
check("6 'Brew Coffee' vs 'Brown Coffee' (85%): unclear, not joined", pid(f) is None and "(85%)" in out, out)
set_clip(f, 0, place_id="new")
out = run(f)
check('6 team wrote "new": new place made',
      bool(tc.PLACE_ID.fullmatch(pid(f) or "")) and pid(f) != BR and "the team said: a different place" in out
      and entry(pid(f))["place_name"] == "Brew Coffee", out)

g = clip("PP-016", dict(place_name="Han Jan"))
out = run(g)
check("7 short name inside a long one: unclear", pid(g) is None and "name inside the other" in out, out)

km = clip("PP-017", dict(place_name="ហាងម្ហូបកូរ៉េ", google_maps_url=maps("km")))
run(km)
km_no_coeng = clip("PP-018", dict(place_name="ហាងមហូបកូរ៉េ"))
km_zwsp = clip("PP-019", dict(place_name="ហាង​ម្ហូប កូរ៉េ"))
out = run(km_no_coeng, km_zwsp)
check("8 Khmer missing coeng (96%): unclear, not joined automatically", pid(km_no_coeng) is None
      and "Khmer names are always checked by the team" in out, out)
check("8 Khmer with zero-width space: exact match", pid(km_zwsp) == pid(km) is not None, out)

mon = clip("PP-020", dict(place_name="Independence Monument", google_maps_url=LONG))
run(mon)
mon_km = clip("PP-021", dict(place_name="វិមានឯករាជ្យ", google_maps_url="https://maps.app.goo.gl/abc123"))
out = run(mon_km)
check("9 Khmer name + Share link to the same place: matched by Maps link", pid(mon_km) == pid(mon) is not None
      and "same Google Maps link" in out and "វិមានឯករាជ្យ" in entry(pid(mon))["aliases"], out)

put({"place_id": "tvna_p_0800", "place_name": "No Link Yet Cafe", "aliases": [], "area": None,
     "google_maps_url": None, "photos": []})
h = clip("PP-022", dict(place_name="No Link Yet Cafe", google_maps_url=LONG2.replace(FID, "0x1:0x2")))
out = run(h)
check("10 Maps link added to a place that had none ",
      pid(h) == "tvna_p_0800" and "Maps link added" in out and bool(entry("tvna_p_0800")["google_maps_url"]), out)
h2 = clip("PP-023", dict(place_name="Hanjang Coffee & Eatery", google_maps_url=LONG2.replace(FID, "0x3:0x4")))
out = run(h2)
check("10 same name, different Maps link: unclear (another branch or another place?)",
      pid(h2) is None and f"another branch (write {HJ})" in out, out)

off = clip("PP-024", dict(place_name="Brown Coffee", google_maps_url="https://maps.app.goo.gl/offline"))
out = run(off)
check("11 link can't be read: name check used instead (exact name -> Brown Coffee)", pid(off) == BR, out)
check("11 problem listed", "Maps link problems (1):" in out and "no connection" in out
      and "Checked by name instead" in out, out)

two = [clip("PP-025", dict(place_name="Sunrise Coffee House A", google_maps_url=maps("SunA"))),
       clip("PP-026", dict(place_name="Sunrise Coffee House B", google_maps_url=maps("SunB")))]
out = run(*two)
check("12 '...House A' vs '...House B' (94%): B is unclear, not joined", pid(two[1]) is None and "(94%)" in out, out)
set_clip(two[1], 0, place_id="new")
run(two[1])
s = clip("PP-027", dict(place_name="Sunrise Coffee House"))
out = run(s)
check("12 two places 95%+: unclear, both suggested", pid(s) is None and pid(two[0]) != pid(two[1])
      and pid(two[0]) in out and pid(two[1]) in out, out)

rej = clip("PP-028", dict(place_name="Tea Kingdom", verification_status="rejected"), dict(place_name=None),
           dict(place_name="X", place_id="tvna_p_9999"))
out = run(rej)
check("13 rejected / no name skipped, unknown id reported", "skipped (2)" in out
      and "tvna_p_9999 has no place in the database" in out and pid(rej) is None, out)

before = snap()
out = run(*sorted(CLIPS_DB))
check("14 run everything again: no place file changed, no new places", snap() == before and "new (0)" in out, out)

# R. run it twice: every kind of value -> the 2nd run changes nothing
NAMES = ["Alpha Bakery", "Mekong Grill", "Lotus Spa", "Kampot Pepper House", "Riverside Noodles",
         "Golden Tuk Tuk Bar", "Jasmine Tea Room", "Orchid Florist"]
for i, (kind, over, drop) in enumerate([
        ("place_id null", {}, None), ('place_id ""', {"place_id": ""}, None), ("place_id missing", {}, "place_id"),
        ("place_name_alt null", {"place_name_alt": None}, None), ('place_name_alt ""', {"place_name_alt": ""}, None),
        ("place_name_alt missing", {}, "place_name_alt"), ('google_maps_url ""', {"google_maps_url": ""}, None),
        ("google_maps_url missing", {}, "google_maps_url")]):
    has_link = "google_maps_url" not in over and drop != "google_maps_url"
    p = clip(f"PP-2{i:02d}", dict(place_name=NAMES[i], **({"google_maps_url": maps(NAMES[i])} if has_link else {}), **over))
    if drop:
        del CLIPS_DB[p]["fields"][0][drop]
    out1 = run(p)
    raw, places_raw = saved(p), snap()
    out = run(p)
    first = (pid(p) or "").startswith("tvna_p_")
    check(f"R {kind}: 1st run gives a new place_id; 2nd run changes nothing (clip and place files)",
          first and saved(p) == raw and snap() == places_raw
          and "new (0)" in out and "matched (0)" in out, (out1, out))

# R. Maps links: the 2nd run reads none (every place already has a place_id)
NET = []
_open = FakeOpener.open
def counted_open(self, request, timeout=None):
    NET.append(request.full_url)
    return _open(self, request, timeout)
FakeOpener.open = counted_open
ROUTES["https://maps.app.goo.gl/twice"] = LONG.replace(FID, "0x31095100aaaa:0x1111")
mp = clip("PP-299", dict(place_name="Twice Cafe", google_maps_url="https://maps.app.goo.gl/twice"))
NET.clear()
run(mp)
first, raw, places_raw = len(NET), saved(mp), snap()
NET.clear()
out = run(mp)
check("R short Maps link: 1st run reads it; 2nd run reads no link and changes nothing",
      first >= 1 and not NET and saved(mp) == raw and snap() == places_raw and bool(pid(mp)), (first, NET, out))
NET.clear()
run(*sorted(CLIPS_DB))
raw_all = {q: saved(q) for q in CLIPS_DB}
places_raw = snap()
NET.clear()
out = run(*sorted(CLIPS_DB))
check("R all clips: 2nd run changes no file (unclear places stay unclear)",
      all(saved(q) == v for q, v in raw_all.items()) and snap() == places_raw
      and "new (0)" in out and "new aliases" not in out
      and f'PP-010  "Han-Jan Coffee & Eatery" -> {HJ} (has a place_id; another district "Daun Penh"' in out, out)
check("R 2nd run: a different district is reported again (nothing changed, so stage 6's warning is explained)",
      'another district "Daun Penh", the place file keeps "Chamkar Mon"' in out, out)

# S. hand-typed values and broken connections
sp = clip("PP-300", dict(place_name="Saffron Lane", place_name_alt="Saffron", google_maps_url=maps("Saffron")))
run(sp)
e = entry(pid(sp)) if pid(sp) else {}
check('S1 place_name_alt typed as one text, not a list: saved as one alias, not letters',
      e.get("aliases") == ["Saffron Lane", "Saffron"], e)
sn = clip("PP-306", dict(place_name="Empty Link Bistro", google_maps_url=""))
run(sn)
e = entry(pid(sn)) if pid(sn) else {}
check('S2 google_maps_url "" in a clip -> null in the place file', "google_maps_url" in e and e["google_maps_url"] is None, e)

put({"place_id": "tvna_p_0900", "place_name": "Null Alias Cafe", "aliases": None, "area": None, "google_maps_url": None})
put({"place_id": "tvna_p_0901", "place_name": "No Alias Key Bar", "area": []})
na = clip("PP-301", dict(place_name="Null Alias Cafe", place_name_alt=["NA Cafe"]))
nk = clip("PP-302", dict(place_name="No Alias Key Bar"))
try:
    out = run(na, nk)
    crashed = ""
except Exception as ex:  # noqa: BLE001
    out, crashed = "", repr(ex)
check("S3 place file with aliases null or missing: no crash, matched, aliases become a list",
      not crashed and pid(na) == "tvna_p_0900" and pid(nk) == "tvna_p_0901"
      and entry("tvna_p_0900")["aliases"] == ["Null Alias Cafe", "NA Cafe"], crashed or out)

ROUTES["https://maps.app.goo.gl/slow"] = TimeoutError("timed out")
sl = clip("PP-303", dict(place_name="Slow Link Diner", google_maps_url="https://maps.app.goo.gl/slow"))
try:
    out = run(sl)
    crashed = ""
except Exception as ex:  # noqa: BLE001
    out, crashed = "", repr(ex)
check("S4 Maps link times out: no crash, reported, place checked by name",
      not crashed and "maps.app.goo.gl/slow: no connection (TimeoutError)" in out and bool(pid(sl)), crashed or out)

ROUTES["https://maps.app.goo.gl/ctrlc"] = KeyboardInterrupt()
first = clip("PP-304", dict(place_name="Brand New Noodle Bar", google_maps_url=maps("Brand New")))
stop = clip("PP-305", dict(place_name="Stopped Cafe", google_maps_url="https://maps.app.goo.gl/ctrlc"))
raw_first, places_raw = saved(first), snap()
try:
    run(first, stop)
    stopped = False
except KeyboardInterrupt:
    stopped = True
check("S5 Ctrl-C in the middle of a run: nothing written (no clip with a place_id that has no place file)",
      stopped and saved(first) == raw_first and snap() == places_raw)

# V. only places the team approved (verified) get a place_id
ROUTES["https://maps.app.goo.gl/waiting"] = LONG.replace(FID, "0x31095100bbbb:0x2222")
STATUSES = [("needs_review", "needs_review"), ("auto_added", "auto_added"), ("null", None), ('""', ""),
            ("missing", MISSING := object()), ('"Verified" (typo)', "Verified")]
waiting = []
for i, (kind, status) in enumerate(STATUSES):
    p = clip(f"PP-40{i}", dict(place_name=f"Waiting Cafe {i}", google_maps_url="https://maps.app.goo.gl/waiting",
                               verification_status=None if status is MISSING else status))
    if status is MISSING:
        del CLIPS_DB[p]["fields"][0]["verification_status"]
    waiting.append(p)
raw_all, places_raw = {q: saved(q) for q in waiting}, snap()
for attempt in ("1st", "2nd"):
    NET.clear()
    out = run(*waiting)
    check(f"V1 {attempt} run, status needs_review / auto_added / null / \"\" / missing / a typo: waiting, "
          "nothing written, no Maps link read",
          "waiting for review (6):" in out and all(saved(q) == v for q, v in raw_all.items())
          and snap() == places_raw and not NET and "new (0)" in out and "matched (0)" in out, (NET, out))
check("V2 each waiting place listed with its status, and the team told what to do",
      all(s in out for s in ['"Waiting Cafe 0" (verification_status "needs_review")',
                             '"Waiting Cafe 2" (verification_status null)', '"Waiting Cafe 3" (verification_status "")',
                             '"Waiting Cafe 4" (verification_status null)', '"Waiting Cafe 5" (verification_status "Verified")'])
      and 'writes "verification_status": "verified". Then run this again.' in out, out)

known = entry(HJ)
team_id = clip("PP-410", dict(place_name="Hanjan Cafe Unchecked", place_id=HJ, area="Sen Sok",
                              verification_status="needs_review"))
team_rej = clip("PP-411", dict(place_name="Hanjan Cafe Rejected", place_id=HJ, area="Dangkao",
                               verification_status="rejected"))
places_raw = snap()
out = run(team_id, team_rej)
check("V3 team wrote a place_id but the place is not verified (waiting) or rejected (skipped): "
      "no alias, district or link saved",
      snap() == places_raw and "waiting for review (1):" in out and "skipped (1)" in out
      and entry(HJ) == known
      and f'(verification_status "needs_review"; has place_id {HJ}, not published until verified)' in out, out)
cb = clip("PP-413", dict(place_name="Reviewed Cafe", verification_status="auto_added", cleaned_by="Dara"))
out = run(cb)
check("V3b cleaned_by filled but status not verified: waiting, and the team is told to write verified",
      pid(cb) is None and 'cleaned_by is filled: write "verified" if the place is checked' in out, out)

swap = clip("PP-412", dict(place_name="Moonlight Noodle House", place_name_alt=["Moon Night Noodle House"],
                           google_maps_url=maps("Moonlight"), verification_status="needs_review"))
out = run(swap)
check("V4 before the review: no place made", pid(swap) is None and "new (0)" in out, out)
set_clip(swap, 0, verification_status="verified")
out = run(swap)
e = entry(pid(swap)) if pid(swap) else {}
check("V5 after the team sets verified: new place, named after the clip's place_name, other name kept as alias",
      "new (1):" in out and e.get("place_name") == "Moonlight Noodle House"
      and e.get("aliases") == ["Moonlight Noodle House", "Moon Night Noodle House"], (out, e))
raw, places_raw = saved(swap), snap()
out = run(swap)
check("V6 2nd run after verified: nothing changes", saved(swap) == raw and snap() == places_raw
      and "skipped (1)" in out, out)

# W. a clip calls a known place something else: 5c says once which name the website keeps
put({"place_id": "tvna_p_0950", "place_name": "Old Gemini Name Noodle House",
     "aliases": ["Old Gemini Name Noodle House"], "area": None})
fixed = clip("PP-420", dict(place_name="Right Name", place_id="tvna_p_0950"))
out = run(fixed)
check("W1 team-set place_id with a new name: alias saved, and the report says the website name stays",
      'has a place_id; new aliases: Right Name; website name stays "Old Gemini Name Noodle House"' in out
      and entry("tvna_p_0950")["place_name"] == "Old Gemini Name Noodle House", out)
out = run(fixed)
check("W2 2nd run: skipped, the note is not repeated", "website name stays" not in out and "skipped (1)" in out, out)
fz = clip("PP-421", dict(place_name="Old Gemini Name Noodle Houze"))
out = run(fz)
check("W3 fuzzy match: the report says the website name stays", pid(fz) == "tvna_p_0950"
      and 'website name stays "Old Gemini Name Noodle House"' in out, out)
same = clip("PP-422", dict(place_name="old gemini name noodle-house"))
out = run(same)
check("W4 same name in other capitals: no note", pid(same) == "tvna_p_0950" and "website name stays" not in out, out)

# Area typed by the team as one district (text), not a list
t1 = clip("PP-430", dict(place_name="Text Area Tea House", area="Sen Sok", google_maps_url=maps("TextArea")))
out = run(t1)
new_place = pid(t1)
check("T1 new place: its district saved as text in its place file", bool(new_place) and entry(new_place)["area"] == "Sen Sok", out)
t2 = clip("PP-431", dict(place_name="Text Area Tea House", area="Daun Penh"))
out = run(t2)
check("T2 match with another district: first kept, reported", pid(t2) == new_place and entry(new_place)["area"] == "Sen Sok"
      and 'another district "Daun Penh", the place file keeps "Sen Sok"' in out, out)
t3 = clip("PP-432", dict(place_name="No District Yet Cafe", google_maps_url=maps("NoDistrict")))
run(t3)
t3_id = pid(t3)
t4 = clip("PP-433", dict(place_name="No District Yet Cafe", area="Dangkao"))
out = run(t4)
check("T3 place with no district: the next clip's district fills it", entry(t3_id)["area"] == "Dangkao"
      and "district added: Dangkao" in out, out)
set_entry_area(t3_id, ["Dangkao", "Sen Sok"])
t5 = clip("PP-434", dict(place_name="No District Yet Cafe", area="Dangkao"))
out = run(t5)
check("T4 old place with a list: read, saved back as one district (the first)",
      entry(t3_id)["area"] == "Dangkao" and "another district" not in out, out)
check("T5 old list with two districts: the one left out is named", "district saved as text (left out: Sen Sok)" in out, out)

set_entry_area(t3_id, "BKK1")
t6 = clip("PP-435", dict(place_name="No District Yet Cafe", place_name_alt=["No District Yet Cafe BKK1"]))
out = run(t6)
check("T6 hand-typed area that is not a district, clip with no district: kept, not erased",
      pid(t6) == t3_id and entry(t3_id)["area"] == "BKK1", out)
t7 = clip("PP-436", dict(place_name="No District Yet Cafe", area="Chamkar Mon"))
out = run(t7)
check("T7 hand-typed area that is not a district, clip with a district: replaced, and the report says so",
      entry(t3_id)["area"] == "Chamkar Mon" and 'district added: Chamkar Mon (was "BKK1", not a district)' in out, out)

# A place with a place_id, another name and another district: the district note every run, the name note once
wn = clip("PP-440", dict(place_name="Text Area Tea Shop", place_id=new_place, area="Dangkao"))
out1 = run(wn)
out2 = run(wn)
check("W5 1st run: new alias, other district and website name all said",
      "new aliases: Text Area Tea Shop" in out1 and 'another district "Dangkao"' in out1 and "website name stays" in out1, out1)
check("W5 2nd run: only the district note again, website name not repeated",
      'another district "Dangkao"' in out2 and "website name stays" not in out2, out2)

# A clip that already has its place_id and adds nothing new: the place file's area is still put right and saved
set_entry_area(t3_id, "ចំការមន")
out = run(t7)
check("T8 area typed in Khmer in the place file: saved as the English name, and the report says so",
      entry(t3_id)["area"] == "Chamkar Mon" and 'district written as in areas.json: "Chamkar Mon" (was "ចំការមន")' in out, out)
before = snap()
out = run(t7)
check("T8 R 2nd run: nothing changes, nothing said", snap() == before and "written as in areas.json" not in out, out)
set_entry_area(t3_id, " Chamkar Mon ")
run(t7)
check("T8b district with extra spaces: saved trimmed", entry(t3_id)["area"] == "Chamkar Mon", entry(t3_id))
t9 = clip("PP-437", dict(place_name="No District Yet Cafe"))
for old_area, want in [(["BKK1", "near market"], "BKK1"), ([], None), ([None, " "], None)]:
    set_entry_area(t3_id, old_area)
    out = run(t9)
    check(f"T9 old list with no district {old_area}, clip with none: saved as text {want!r}, not left a list",
          entry(t3_id)["area"] == want and "area saved as text" in out, out)
    before = snap()
    run(t9)
    check(f"T9 R {old_area}: 2nd run changes nothing", snap() == before)

# M. fresh ids
put({"place_id": "tvna_p_0001", "place_name": "Old One", "aliases": [], "area": None, "google_maps_url": None, "photos": []})
put({"place_id": "tvna_p_89a8cdcf55", "place_name": "Maps Id Place", "aliases": [], "area": None, "google_maps_url": None, "photos": []})
put({"place_id": "tvna_p_0007", "place_name": "Seventh", "aliases": [], "area": None, "google_maps_url": None, "photos": []})
n1 = clip("PP-500", dict(place_name="Brand New Counted Cafe"))
run(n1)
check("M2 a new place gets a fresh id, not an existing one",
      bool(tc.PLACE_ID.fullmatch(pid(n1) or "")) and pid(n1) not in {"tvna_p_0001", "tvna_p_89a8cdcf55", "tvna_p_0007"},
      pid(n1))

ml = clip("PP-307", dict(place_name="List Link Lounge", google_maps_url=["https://maps.app.goo.gl/x"]))
try:
    out = run(ml)
    crashed = ""
except Exception as ex:  # noqa: BLE001
    out, crashed = "", repr(ex)
check("S2b google_maps_url typed as a list: no crash", not crashed and bool(pid(ml)), crashed or out)

target = WORK / "save" / "x.json"
try:
    tc.save_json(target, {"bad": object()})
    raised = False
except TypeError:
    raised = True
check("M7 a save that fails part way leaves no .part file and no half file", raised
      and not target.exists() and not list((WORK / "save").glob("*.part")))
check("M7 no half-written (.part) file left anywhere", not list(WORK.rglob("*.part")), list(WORK.rglob("*.part")))

# D. the store: write order, one transaction, errors, ids (a clean store)
CLIPS_DB.clear()
PLACES_DB.clear()
LOG.clear()
FakeConn.opened = 0
o1 = clip("PP-600", dict(place_name="Zinc Bakery", google_maps_url=maps("Order1")))
o2 = clip("PP-601", dict(place_name="Quartz Noodles", google_maps_url=maps("Order2")))
out = run(o1, o2)
kinds = [k for k, _ in LOG]
check("D1 every place is written before any clip, in one transaction",
      kinds == ["place", "place", "clip", "clip"] and FakeConn.opened == 1, (LOG, FakeConn.opened))

o3 = clip("PP-602", dict(place_name="Velvet Gym", google_maps_url=maps("Order3")))
before_places, before_clip = snap(), saved(o3)
FAIL["clip"] = o3
out = run(o3)
FAIL["clip"] = None
check("D2 a clip that fails to save: nothing saved (no place without its clip), 'Database error ... Stopped the run.'",
      snap() == before_places and saved(o3) == before_clip and "Database error: write failed" in out
      and "Stopped the run." in out and "Next:" not in out, out)
out = run(o3)
check("D2 run again after the fault: it works", pid(o3) is not None and "new (1):" in out, out)

LOG.clear()
FakeConn.opened = 0
p1 = clip("PP-603", dict(place_name="Mango Studio", google_maps_url=maps("Preview")))
before_places, before_clip = snap(), saved(p1)
result = s5c.match_clips([copy.deepcopy(CLIPS_DB[p1])], FakePlaceStore(), tc.load_areas(tc.AREAS_FILE), apply=False)
check("D3 apply=False: report is full, nothing written, no transaction opened",
      len(result["report"]["new"]) == 1 and result["applied"] is False and not LOG and FakeConn.opened == 0
      and snap() == before_places and saved(p1) == before_clip and pid(p1) is None, result["report"])

check("D4 no ids = every clip in the store", f"PP-603  \"Mango Studio\"" in run() and pid(p1) is not None)
before_places, before_clips = snap(), copy.deepcopy(CLIPS_DB)
out = run()
check("D4 R no ids, run again: nothing changes", snap() == before_places and CLIPS_DB == before_clips
      and "new (0)" in out and "matched (0)" in out, out)

before_places, before_clips = snap(), copy.deepcopy(CLIPS_DB)
for label, ids, want in [("not an id", ["data/clips/PP-001.json"], "is not like PP-001"),
                         ("an id that is not there", ["PP-ffff"], "No clip PP-ffff in the database")]:
    out = run(o1, *ids)
    check(f"D5 {label}: run stops, nothing changed", want in out and "Nothing changed" in out
          and snap() == before_places and CLIPS_DB == before_clips and "new (" not in out, out)

FAIL["read"] = True
out = run()
FAIL["read"] = False
check("D6 database down when reading: 'Database error ... Stopped the run.'",
      "Database error: database down" in out and "Stopped the run." in out, out)

print(f"\n{sum(results)}/{len(results)} passed")
shutil.rmtree(WORK, ignore_errors=True)
sys.exit(0 if all(results) else 1)
