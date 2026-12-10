"""Offline checks for stage6_build_final_dataset.py: every kind of value (filled, null, "", missing), run twice.
Fake stores: the clips and places are test dicts kept in temp .json files; the fake stores hand them back as the DB would."""
import contextlib
import copy
import io
import json
import shutil
import sys
import tempfile
import traceback
from pathlib import Path

import psycopg

PIPE = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(PIPE))
import tvna.stages.stage6_build_final_dataset as s6  # noqa: E402
from fake_stores import FakeFinalStore  # noqa: E402

WORK = Path(tempfile.mkdtemp(prefix="tvna-test-"))
CLIPS = WORK / "clips"
CLIPS.mkdir(parents=True)
PLACES, OUT = WORK / "places", WORK / "final_dataset.json"
MISSING = object()

results = []
def check(name, cond, detail=""):
    results.append(cond)
    print(("PASS " if cond else "FAIL ") + name + ("" if cond else f"\n     {detail}"))

def load(p):
    return json.loads(Path(p).read_text(encoding="utf-8"))

def write(p, data):
    Path(p).write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")

PHOTO = {"url": "https://res.cloudinary.com/t/image/upload/v1/tvna/places/p.jpg", "source": "Google Maps",
         "credit": "Dara S.", "sha256": "a" * 64}

def write_places(entries):
    """One file per place, as stage 5c makes them (with one photo, as 5d adds it, unless photos is given);
    old files are removed first."""
    shutil.rmtree(PLACES, ignore_errors=True)
    PLACES.mkdir()
    for e in entries:
        write(PLACES / f"{e['place_id']}.json", e if "photos" in e else e | {"photos": [PHOTO]})

def drop_missing(d):
    return {k: v for k, v in d.items() if v is not MISSING}

def place(**over):
    return drop_missing(dict(place_id=None, place_name="Tea Kingdom", place_name_alt=[], category="cafe",
                             area=None, speaker_opinion="Good tea", verification_status="verified") | over)

def clip(name, places, creator="@tester", fields_value=MISSING, source=MISSING):
    c = load(PIPE / "templates/tvna_clip_template.json")
    c["clip_id"] = name
    c["source"]["creator"] = creator
    if creator is MISSING:
        del c["source"]["creator"]
    if source is not MISSING:
        c["source"] = source
    c["fields"] = places if fields_value is MISSING else fields_value
    p = CLIPS / f"{name}.json"
    write(p, c)
    return p

FAIL = {"db": False}

class FakeConn:
    pass

class FakeClipStore:
    conn = FakeConn()
    def get(self, clip_id):
        p = CLIPS / f"{clip_id}.json"
        return load(p) if p.is_file() else None
    def all(self):
        return [load(p) for p in sorted(CLIPS.glob("*.json"))]
    def all_for_build(self):
        return self.all()
    def get_for_build(self, clip_id):
        return self.get(clip_id)

class FakePlaceStore:
    def __init__(self, conn):
        pass
    def all(self):
        return [copy.deepcopy(load(p)) for p in sorted(PLACES.glob("*.json"))]

@contextlib.contextmanager
def fake_clip_store(connect):
    if FAIL["db"]:
        raise psycopg.OperationalError("database down")
    yield FakeClipStore()

FINAL = FakeFinalStore()
s6.clip_store, s6.PlaceStore, s6.connect_db = fake_clip_store, FakePlaceStore, lambda: None
s6.FinalDatasetStore = lambda conn: FINAL

real_build = s6.build

def build_and_keep(clips, places, areas, final_store=None, only=None):
    """Stage 6 writes no file; keep what a successful run built in OUT, so the checks can read the records."""
    real_build(clips, places, areas, final_store, only)
    write(OUT, s6.build_records(clips, places, areas)[0])

s6.build = build_and_keep

def run(*ids, ids_given=True, db_line=False):
    """Run stage 6. With clip ids the table is written too; its count line (it differs on a 2nd run) is cut unless db_line."""
    ids = ids or ([p.stem for p in sorted(CLIPS.glob("*.json"))] if ids_given else [])
    sys.argv = ["stage6_build_final_dataset.py", *ids]
    out, code = io.StringIO(), 0
    with contextlib.redirect_stdout(out):
        try:
            s6.main()
        except SystemExit as e:
            if e.code is None or isinstance(e.code, int):
                code = e.code or 0
            else:  # sys.exit("message"): Python prints it and exits with 1
                out.write(str(e.code))
                code = 1
        except Exception:
            code = "crashed"
            out.write(traceback.format_exc())
    text = out.getvalue()
    if ids_given and not db_line:
        text = "".join(l for l in text.splitlines(True) if not l.startswith("database:"))
    return code, text

write_places([
    {"place_id": "tvna_p_0001", "place_name": "Tea Kingdom", "aliases": ["Tea Kingdom", "ធីឃីងដម"],
     "area": ["Tuol Kouk"], "google_maps_url": "https://maps.app.goo.gl/abc123"},
    {"place_id": "tvna_p_0002", "place_name": "Brown Coffee", "aliases": None, "area": None, "google_maps_url": ""},
    {"place_id": "tvna_p_0003", "place_name": "Luv selfie booth", "area": []},
])

# place_id: filled / null / "" / missing / unknown; speaker_opinion: filled / null / "" / missing
clip("PP-001", [place(place_id="tvna_p_0001", area=["tuol kouk", "Toul Kork"], price_range="$1-3"),
                place(place_id="tvna_p_0001", speaker_opinion="")])
clip("PP-002", [place(place_id="tvna_p_0001", speaker_opinion=None)], creator="")
clip("PP-003", [place(place_id="tvna_p_0002", place_name="Brown Coffee", speaker_opinion=MISSING, category=None)], creator=None)
clip("PP-004", [place(place_id="tvna_p_0003", place_name="Luv selfie booth", speaker_opinion="", category=["cafe", "bar", "cafe"])], creator=MISSING)
clip("PP-005", [place(place_id=None), place(place_id=""), place(place_id=MISSING), place(place_id="tvna_p_9999"),
                place(place_id="tvna_p_0002", verification_status="rejected")])
# fields and source: null / "" / missing (stage 4 or stage 1 not run yet)
clip("PP-006", None)
clip("PP-007", None, fields_value="")
clip("PP-008", None, fields_value=None)
clip("PP-009", None, source=None)
clip("PP-010", None, source=MISSING)
c = load(CLIPS / "PP-010.json")
del c["fields"], c["source"]
write(CLIPS / "PP-010.json", c)

code, out = run()
check("1 runs on every kind of value without crashing", code == 0 and OUT.exists(), out)
data = load(OUT) if OUT.exists() else []
rec = {r["place_id"]: r for r in data}
check("2 only places with a known place_id, not rejected", sorted(rec) == ["tvna_p_0001", "tvna_p_0002", "tvna_p_0003"],
      sorted(rec))
check("3 unknown place_id is a warning", "tvna_p_9999 has no place in the database, so not published" in out, out)

text = OUT.read_text(encoding="utf-8") if OUT.exists() else ""
check('4 no "" in the output: empty values are null', '""' not in text, text)
r1, r2, r3 = rec.get("tvna_p_0001", {}), rec.get("tvna_p_0002", {}), rec.get("tvna_p_0003", {})
check("5 Maps link: filled kept, \"\" -> null, missing -> null",
      r1.get("google_maps_url") == "https://maps.app.goo.gl/abc123" and r2.get("google_maps_url") is None
      and r3.get("google_maps_url") is None, (r1, r2, r3))
m1 = {m["clip_id"]: m for m in r1.get("mentions", [])}
check('6 speaker_opinion: same place twice in one clip -> one mention; "" left out',
      m1.get("PP-001", {}).get("speaker_opinion") == "Good tea", m1)
check('7 speaker_opinion null / "" / missing -> null',
      m1.get("PP-002", {}).get("speaker_opinion") is None
      and r2.get("mentions", [{}])[0].get("speaker_opinion", "x") is None
      and r3.get("mentions", [{}])[0].get("speaker_opinion", "x") is None, (m1, r2, r3))
check('8 creator "" / null / missing -> null, not counted in popularity, warned',
      m1.get("PP-002", {}).get("creator") is None and r1.get("popularity") == 1 and r2.get("popularity") == 0
      and r3.get("popularity") == 0 and r3.get("mentions", [{}])[0].get("creator", "x") is None
      and all(f"PP-00{n}: no creator" in out for n in (2, 3, 4)), (r1, out))
check("9 lists: values from every clip, no repeats; area is one real district, null when none",
      r1.get("price_range") == ["$1-3"] and r1.get("category") == ["cafe"] and r1.get("area") == "Tuol Kouk"
      and r2.get("area", "x") is None and r3.get("area", "x") is None
      and "area 'Toul Kork' is not a district" in out and "more than one district" not in out, (r1, r2, r3, out))

check("9 category: old text = one item, a list is merged without repeats, null -> []",
      r1.get("category") == ["cafe"] and r3.get("category") == ["cafe", "bar"] and r2.get("category") == [],
      (r1.get("category"), r2.get("category"), r3.get("category")))

# D. one name per place on the website
template = load(PIPE / "templates/tvna_final_dataset_template.json")[0]
check("D1 one name: place_name from places.json, no place_name_alt, aliases not published",
      r1.get("place_name") == "Tea Kingdom" and all("place_name_alt" not in r and "aliases" not in r for r in data)
      and "ធីឃីងដម" not in text, r1)
check("D2 every record has exactly the template's keys, in the same order",
      bool(data) and all(list(r) == list(template) for r in data)
      and all(list(m) == list(template["mentions"][0]) for r in data for m in r["mentions"]),
      (list(template), [list(r) for r in data]))

raw_out = OUT.read_bytes() if OUT.exists() else b""
raw_in = {p: p.read_bytes() for p in [*PLACES.glob("*.json"), *CLIPS.glob("*.json")]}
code2, out2 = run()
check("R 2nd run: same output byte for byte, no clip or places.json changed",
      code2 == 0 and OUT.read_bytes() == raw_out and all(p.read_bytes() == b for p, b in raw_in.items()), out2)
check("R 2nd run: same report", out2 == out, (out, out2))

# S. hand-edited values (a clip always has its clip_id in the database)
write_places([{"place_id": "tvna_p_0001", "place_name": "Tea Kingdom", "aliases": ["", None, "Tea Kingdom", "TK"],
                "area": [], "google_maps_url": None},
               {"place_id": "tvna_p_0002", "place_name": "Brown Coffee", "aliases": "Brown", "area": []}])
for f in CLIPS.glob("*.json"):
    f.unlink()
for n, creator in [(1, "@a"), (2, "@b"), (3, "   ")]:
    c = clip(f"PP-1{n:02d}", [place(place_id="tvna_p_0001"), place(place_id="tvna_p_0002", place_name="Brown Coffee")],
             creator=creator)
code, out = run()
rec = {r["place_id"]: r for r in load(OUT)} if OUT.exists() else {}
r1, r2 = rec.get("tvna_p_0001", {}), rec.get("tvna_p_0002", {})
check('S1 aliases with "" / null / a typed text: no crash, never published',
      code == 0 and r1.get("place_name") == "Tea Kingdom" and r2.get("place_name") == "Brown Coffee"
      and "place_name_alt" not in r1 and "aliases" not in r1 and "TK" not in OUT.read_text(encoding="utf-8"), (r1, r2))
check("S2 each clip is its own mention (its clip_id), popularity counts both creators",
      [m["clip_id"] for m in r1.get("mentions", [])] == ["PP-101", "PP-102", "PP-103"] and r1.get("popularity") == 2,
      r1)
m3 = next((m for m in r1.get("mentions", []) if m["clip_id"] == "PP-103"), {})
check('S3 creator of only spaces -> null, warned, not counted',
      "creator" in m3 and m3["creator"] is None and "PP-103: no creator" in out, (r1, out))

# N. place_name in places.json edited by hand: filled with spaces / null / "" / missing / a list / a number
for f in CLIPS.glob("*.json"):
    f.unlink()
names = {"tvna_p_0001": " Tea Kingdom ", "tvna_p_0002": None, "tvna_p_0003": "", "tvna_p_0004": MISSING,
         "tvna_p_0005": ["Wat Botum Park"], "tvna_p_0006": 5}
nameless = ("tvna_p_0002", "tvna_p_0003", "tvna_p_0004", "tvna_p_0005", "tvna_p_0006")
write_places([drop_missing({"place_id": i, "place_name": n, "aliases": ["Old Name"], "area": []}) for i, n in names.items()])
clip("PP-201", [place(place_id=i) for i in names])
code, out = run()
rec = {r["place_id"]: r for r in load(OUT)} if OUT.exists() else {}
check("N1 place_name with spaces is trimmed",
      code == 0 and rec.get("tvna_p_0001", {}).get("place_name") == "Tea Kingdom", (code, out, rec))
check('N2 place_name null / "" / missing / a list / a number: no crash, null (not an alias), warned',
      code == 0 and all(i in rec and rec[i]["place_name"] is None for i in nameless)
      and all(f"{i}: no place_name, so the website shows no name" in out for i in nameless)
      and "Old Name" not in OUT.read_text(encoding="utf-8") and "tvna_p_0001: no place_name" not in out, (out, rec))
raw_out = OUT.read_bytes()
code2, out2 = run()
check("N3 2nd run: same output and report", code2 == 0 and OUT.read_bytes() == raw_out and out2 == out, out2)

# W. spaces-only text, repeated opinions, a name the team checked that differs from places.json
for f in CLIPS.glob("*.json"):
    f.unlink()
write_places([{"place_id": "tvna_p_0001", "place_name": "Luv selfie booth", "aliases": ["ALWAYS selfie booth"],
                "area": [], "google_maps_url": "   "},
               {"place_id": "tvna_p_0002", "place_name": "Brown Coffee", "area": [], "google_maps_url": 7}])
clip("PP-301", [place(place_id="tvna_p_0001", speaker_opinion="Good tea"),
                place(place_id="tvna_p_0001", speaker_opinion=" good  TEA "),
                place(place_id="tvna_p_0001", speaker_opinion="Nice staff")], creator=" @a ")
clip("PP-302", [place(place_id="tvna_p_0002", place_name="Brown Coffee", speaker_opinion="   ")], creator=5)
clip("PP-303", [place(place_id="tvna_p_0001", place_name="ALWAYS selfie booth", verification_status="verified"),
                place(place_id="tvna_p_0001", place_name="ALWAYS selfie booth", verification_status="verified")])
clip("PP-304", [place(place_id="tvna_p_0001", place_name="Always Selfie-Booth", verification_status="needs_review")])
clip("PP-305", [place(place_id="tvna_p_0001", place_name="LUV Selfie Booth", verification_status="verified")])
code, out = run()
rec = {r["place_id"]: r for r in load(OUT)} if OUT.exists() else {}
r1, r2 = rec.get("tvna_p_0001", {}), rec.get("tvna_p_0002", {})
m1 = {m["clip_id"]: m for m in r1.get("mentions", [])}
check("W1 Maps link of only spaces, or a number: null",
      code == 0 and r1.get("google_maps_url") is None and r2.get("google_maps_url") is None, (code, out, r1, r2))
check("W2 opinion of only spaces -> null; creator with spaces trimmed; creator typed as a number -> null",
      r2.get("mentions", [{}])[0].get("speaker_opinion", "x") is None and m1.get("PP-301", {}).get("creator") == "@a"
      and r2.get("mentions", [{}])[0].get("creator", "x") is None, (r1, r2))
check("W3 same place twice in one clip: the same opinion is not repeated, a different one is joined",
      m1.get("PP-301", {}).get("speaker_opinion") == "Good tea; Nice staff", m1.get("PP-301"))
check("W4 verified clips with other spellings: published under the places.json name, no warning (5c says it once)",
      r1.get("place_name") == "Luv selfie booth" and "PP-303" not in out and "PP-305" not in out
      and {"PP-303", "PP-305"} <= set(m1), (out, m1))
check("W5 unchecked clip: left out, warned once with its status",
      out.count('PP-304 "Always Selfie-Booth": verification_status "needs_review", not verified by the team, '
                'left out') == 1 and "PP-304" not in m1, out)
raw_out = OUT.read_bytes() if OUT.exists() else b""
code2, out2 = run()
check("W6 2nd run: same output and report", code2 == 0 and OUT.read_bytes() == raw_out and out2 == out, out2)

# V. only places the team approved (verified) are published
for f in CLIPS.glob("*.json"):
    f.unlink()
write_places([{"place_id": "tvna_p_0001", "place_name": "Tea Kingdom", "aliases": [], "area": []}])
clip("PP-501", [place(place_id="tvna_p_0001", speaker_opinion="Checked")], creator="@ok")
for i, status in enumerate(["needs_review", "auto_added", None, "", MISSING, "Verified"], start=2):
    clip(f"PP-50{i}", [place(place_id="tvna_p_0001", verification_status=status, speaker_opinion="Not checked")],
         creator=f"@c{i}")
clip("PP-509", [place(place_id=None, verification_status="needs_review")], creator="@n")
code, out = run()
rec = {r["place_id"]: r for r in load(OUT)} if OUT.exists() else {}
r1 = rec.get("tvna_p_0001", {})
shown = ['"needs_review"', '"auto_added"', "null", '""', "null", '"Verified"']
check('V1 status needs_review / auto_added / null / "" / missing / a typo: left out, warned with the status; '
      "verified published",
      code == 0 and [m["clip_id"] for m in r1.get("mentions", [])] == ["PP-501"] and r1.get("popularity") == 1
      and all(f'PP-50{i} "Tea Kingdom": verification_status {shown[i - 2]}, not verified by the team, left out'
              in out for i in range(2, 8))
      and "Not checked" not in OUT.read_text(encoding="utf-8"), (out, r1))
check("V2 places with no place_id: counted in one line (5c lists them), not one by one",
      "1 place has no place_id yet, so not published. Stage 5c lists them" in out and "PP-509" not in out, out)
raw_out = OUT.read_bytes()
code2, out2 = run()
check("V3 2nd run: same output and report", code2 == 0 and OUT.read_bytes() == raw_out and out2 == out, out2)

for f in CLIPS.glob("*.json"):
    f.unlink()
clip("PP-601", [place(place_id="tvna_p_0001", verification_status="needs_review"),
                place(place_id="tvna_p_0001", verification_status="needs_review")], creator=None)
clip("PP-602", [place(place_id=None, verification_status="rejected")], creator="")
code, out = run()
check("V4 same unchecked place twice in one clip: warned once",
      out.count('PP-601 "Tea Kingdom": verification_status "needs_review"') == 1, out)
check("V5 no creator warning for a clip with nothing published; a rejected place is not counted as missing an id",
      "no creator" not in out and "no place_id yet" not in out, out)

# A. area: one district per place (branches: next milestone)
for f in CLIPS.glob("*.json"):
    f.unlink()
write_places([drop_missing(e) for e in [
    {"place_id": "tvna_p_0001", "place_name": "Tea Kingdom", "area": "Chamkar Mon"},
    {"place_id": "tvna_p_0002", "place_name": "Brown Coffee", "area": []},
    {"place_id": "tvna_p_0003", "place_name": "Luv selfie booth", "area": None},
    {"place_id": "tvna_p_0004", "place_name": "Beans Barley", "area": MISSING}]])
clip("PP-701", [place(place_id="tvna_p_0001", area="Daun Penh"),
                place(place_id="tvna_p_0002", place_name="Brown Coffee", area="Sen Sok"),
                place(place_id="tvna_p_0003", place_name="Luv selfie booth", area="Daun Penh"),
                place(place_id="tvna_p_0004", place_name="Beans Barley", area="BKK1")])
clip("PP-702", [place(place_id="tvna_p_0002", place_name="Brown Coffee", area=["Daun Penh", "sen sok"])])
code, out = run()
rec = {r["place_id"]: r for r in load(OUT)} if OUT.exists() else {}
area = {k: r.get("area", "x") for k, r in rec.items()}
check("A1 area is one district (text), never a list",
      code == 0 and all(isinstance(a, str) or a is None for a in area.values()), area)
check("A2 places.json district comes first; a different clip district is warned, not shown",
      area.get("tvna_p_0001") == "Chamkar Mon"
      and "tvna_p_0001: more than one district ['Chamkar Mon', 'Daun Penh'], the website shows 'Chamkar Mon'" in out,
      (area, out))
check("A3 places.json area [] / null: the first clip district; two districts across clips warned once",
      area.get("tvna_p_0002") == "Sen Sok" and area.get("tvna_p_0003") == "Daun Penh"
      and out.count("tvna_p_0002: more than one district ['Sen Sok', 'Daun Penh']") == 1
      and "tvna_p_0003: more than one district" not in out, (area, out))
check("A4 places.json area missing, clip has only a non-district: area null, warned",
      area.get("tvna_p_0004", "x") is None and "tvna_p_0004: area 'BKK1' is not a district" in out, (area, out))
bad = clip("PP-703", [place(place_id="tvna_p_0002", place_name="Brown Coffee", area=["Sen Sok", 7])])
code_bad, out_bad = run()
check("A6 area typed as a number: no crash, warned, left out",
      code_bad == 0 and "tvna_p_0002: area '7' is not a district" in out_bad and "area 7 is not text" not in out_bad, out_bad)
bad.unlink()
bad = clip("PP-704", [place(place_id="tvna_p_0002", place_name="Brown Coffee", area=True),
                      place(place_id="tvna_p_0003", place_name="Luv selfie booth", area={"d": 1})])
code_bad, out_bad = run()
check("A7 area typed as true / {...}: no crash, left out with a warning (not silently)",
      code_bad == 0 and 'PP-704 "Brown Coffee": area true is not text, left out' in out_bad
      and 'PP-704 "Luv selfie booth": area {"d": 1} is not text, left out' in out_bad, out_bad)
bad.unlink()
code, out = run()
raw_out = OUT.read_bytes() if OUT.exists() else b""
code2, out2 = run()
check("A5 2nd run: same output and report", code2 == 0 and OUT.read_bytes() == raw_out and out2 == out, out2)

# B. values typed by hand that are not text: never lost or joined without a word
for f in CLIPS.glob("*.json"):
    f.unlink()
write_places([{"place_id": "tvna_p_0001", "place_name": "Tea Kingdom", "area": "Chamkar Mon"}])
clip("PP-801", [place(place_id="tvna_p_0001", price_range=5, menu_items=["milk tea", 2, True, {"x": 1}])])
clip("PP-802", [place(place_id="tvna_p_0001", price_range=10, opening_hours=7.5)], creator="@other")
code, out = run()
r = load(OUT)[0] if OUT.exists() and load(OUT) else {}
check("B1 numbers typed in two clips (5 and 10): both kept as text, not joined into one",
      code == 0 and r.get("price_range") == ["5", "10"] and r.get("opening_hours") == ["7.5"], r)
check("B2 the clips-disagree warning still shows", "clips disagree on price_range: ['5', '10']" in out, out)
check("B3 each value that is not text is warned with its clip",
      'PP-801 "Tea Kingdom": price_range 5 is not text, published as "5"' in out
      and 'PP-802 "Tea Kingdom": price_range 10 is not text, published as "10"' in out, out)
check("B4 true / {...} in a list: left out and warned; the number kept as text",
      r.get("menu_items") == ["milk tea", "2"] and "menu_items true is not text, left out" in out
      and 'menu_items {"x": 1} is not text, left out' in out, (r, out))
raw_out = OUT.read_bytes()
code2, out2 = run()
check("B5 2nd run: same output and report", code2 == 0 and OUT.read_bytes() == raw_out and out2 == out, out2)
clip("PP-803", [place(place_id="tvna_p_0001", category=["restaurant", "cafe"])], creator="@third")
code, out = run()
r = load(OUT)[0] if OUT.exists() and load(OUT) else {}
check("B6 several categories (one clip or many) are all kept, with no clips-disagree warning",
      code == 0 and r.get("category") == ["cafe", "restaurant"] and "disagree on category" not in out, (r, out))

# P. photos (from stage 5d) and each mention's video and cover links
for f in CLIPS.glob("*.json"):
    f.unlink()
two = [dict(PHOTO, url="https://res.cloudinary.com/t/2.jpg", credit="  Beans Barley page ", source="Shop's own page",
            sha256="b" * 64), PHOTO]
write_places([drop_missing({"place_id": f"tvna_p_000{i}", "place_name": n, "area": "Chamkar Mon", "photos": ph})
              for i, n, ph in [(1, "Two Photos", two), (2, "Empty List", []), (3, "Null Photos", None),
                               (4, "Empty Text", ""), (5, "No Photos Key", MISSING), (6, "Six Photos",
                               [dict(PHOTO, sha256=str(k) * 64, url=f"https://r/{k}.jpg") for k in range(6)]),
                               (7, "Http Photo", [dict(PHOTO, url="http://insecure/x.jpg")]), (8, "Text Photos", "https://x.jpg")]])
write(PLACES / "tvna_p_0005.json", {"place_id": "tvna_p_0005", "place_name": "No Photos Key", "area": "Chamkar Mon"})
covers = {"PP-901": ("https://www.tiktok.com/@a/video/1", "https://res.cloudinary.com/t/tvna/covers/PP-901.jpg"),
          "PP-902": (None, None), "PP-903": ("", ""), "PP-904": (MISSING, MISSING), "PP-905": ("  ", "   ")}
for cid, (url, cover) in covers.items():
    c = clip(cid, [place(place_id=f"tvna_p_000{i}") for i in range(1, 9)], creator=f"@{cid}")
    d = load(c)
    for key, value in (("url", url), ("cover_url", cover)):
        if value is MISSING:
            del d["source"][key]
        else:
            d["source"][key] = value
    write(c, d)
code, out = run()
data = load(OUT) if OUT.exists() else []
rec = {r["place_id"]: r for r in data}
r1 = rec.get("tvna_p_0001", {})
check("P1 photos published in order with url, source and credit only (no sha256); credit trimmed",
      code == 0 and r1.get("photos") == [{"url": "https://res.cloudinary.com/t/2.jpg", "source": "Shop's own page",
                                          "credit": "Beans Barley page"},
                                         {"url": PHOTO["url"], "source": "Google Maps", "credit": "Dara S."}]
      and "sha256" not in OUT.read_text(encoding="utf-8"), (code, out, r1))
check('P2 photos [] / null / "" / missing: left out, warned once each with the 5d command',
      all(f"tvna_p_000{i}" not in rec for i in (2, 3, 4, 5))
      and all(out.count(f'tvna_p_000{i} "{n}": no photo yet, so not published. Add 1 to 5: '
                        f"python -m tvna.stages.stage5d_add_photo tvna_p_000{i}") == 1
              for i, n in [(2, "Empty List"), (3, "Null Photos"), (4, "Empty Text"), (5, "No Photos Key")]), (rec, out))
check("P3 a mistake in the photo list (6 photos, an http link, not a list): left out, points to the checker",
      all(f"tvna_p_000{i}" not in rec for i in (6, 7, 8))
      and all(f'tvna_p_000{i} "{n}": 1 photo problem, so not published. See: python -m tvna.stages.stage5d_check_photos' in out
              for i, n in [(6, "Six Photos"), (7, "Http Photo"), (8, "Text Photos")])
      and "7 verified places left out for photos (above)" in out, out)
check("P4 only places with photos published; no creator or place_id warning because of the left-out ones",
      sorted(rec) == ["tvna_p_0001"] and "no creator" not in out and "no place_id" not in out, (sorted(rec), out))
m = {x["clip_id"]: x for x in r1.get("mentions", [])}
check("P5 mention video_url and cover_url: filled kept",
      m.get("PP-901", {}).get("video_url") == covers["PP-901"][0] and m.get("PP-901", {}).get("cover_url") == covers["PP-901"][1], m)
check('P6 video_url and cover_url null / "" / missing / only spaces -> null, never ""',
      all(cid in m and m[cid]["video_url"] is None and m[cid]["cover_url"] is None for cid in ("PP-902", "PP-903", "PP-904", "PP-905"))
      and '""' not in OUT.read_text(encoding="utf-8"), m)
check("P7 photo and mention keys match the template, in order",
      all(list(ph) == list(template["photos"][0]) for ph in r1.get("photos", []))
      and all(list(x) == list(template["mentions"][0]) for x in r1.get("mentions", [])), r1)
raw_out = OUT.read_bytes() if OUT.exists() else b""
raw_in = {q: q.read_bytes() for q in [*PLACES.glob("*.json"), *CLIPS.glob("*.json")]}
code2, out2 = run()
check("P8 2nd run: same output and report, no place or clip file changed",
      code2 == 0 and OUT.read_bytes() == raw_out and out2 == out and all(q.read_bytes() == b for q, b in raw_in.items()), out2)

# Q. fixes from the code review
for f in CLIPS.glob("*.json"):
    f.unlink()
write_places([{"place_id": "tvna_p_0001", "place_name": "Has Photo", "area": "Chamkar Mon",
               "photos": [dict(PHOTO, source="Other: Facebook page  ")]},
              {"place_id": "tvna_p_0002", "place_name": "", "area": "Chamkar Mon", "photos": []}])
c = clip("PP-951", [place(place_id="tvna_p_0001"), place(place_id="tvna_p_0002")])
d = load(c)
d["source"]["url"], d["source"]["cover_url"] = "javascript:alert(1)", "http://insecure/cover.jpg"
write(c, d)
code, out = run()
r = (load(OUT) or [{}])[0] if OUT.exists() else {}
mention = (r.get("mentions") or [{}])[0]
check("Q1 video_url / cover_url that are not https:// links: published as null, warned",
      code == 0 and mention.get("video_url", "x") is None and mention.get("cover_url", "x") is None
      and 'PP-951: source.url "javascript:alert(1)" is not an https:// link, published as null' in out
      and 'PP-951: source.cover_url "http://insecure/cover.jpg" is not an https:// link' in out
      and "javascript" not in OUT.read_text(encoding="utf-8"), (out, r))
check('Q2 photo source trimmed ("Other: Facebook page")', (r.get("photos") or [{}])[0].get("source") == "Other: Facebook page", r)
check('Q3 a place with no name: the photo warning says "(no name)", not "None"',
      "tvna_p_0002 (no name): no photo yet" in out and '"None"' not in out, out)
before = OUT.read_bytes()
write_places([{"place_id": "tvna_p_0001", "place_name": "Beans Barley", "area": "Prampi Makara", "photos": []}])
code, out = run()
check("Q4 every verified place left out for photos: stops (exit 1), final_dataset.json not changed, says why",
      code == 1 and OUT.read_bytes() == before and "Nothing to publish: every verified place still needs a photo" in out
      and 'tvna_p_0001 "Beans Barley": no photo yet' in out and "not changed" in out, out)
code2, out2 = run()
check("Q5 2nd run: same report, file still not changed", (code2, out2) == (code, out) and OUT.read_bytes() == before, out2)

# C. no places, a bad clip id, no ids, a duplicate clip, a database error: a clear message, not a Python error
raw_out = OUT.read_bytes()
write_places([])
code, out = run()
check("C1 no places in the database: says run stage 5c first, exit 1, file not changed",
      code == 1 and "No places in the database" in out and "Run stage 5c first" in out and "Traceback" not in out
      and OUT.read_bytes() == raw_out, out)
write_places([{"place_id": "tvna_p_0001", "place_name": "Has Photo", "area": "Chamkar Mon"}])
before_clips = {p: p.read_bytes() for p in CLIPS.glob("*.json")}
for bad in ("PP-9999", "PP-951.json", "data/clips/PP-951.json", ""):
    code, out = run("PP-951", bad)
    check(f"C2 bad clip id {bad!r}: stops before building, names it, file not changed",
          code == 1 and bad in out and "Nothing changed" in out and "Traceback" not in out
          and OUT.read_bytes() == raw_out, out)
FINAL.rows.clear(), FINAL.published_at.clear()   # the clip-id runs above wrote rows
code, out = run(ids_given=False)
check("C3 no ids = every clip in the database", code == 0 and f"from {len(list(CLIPS.glob('*.json')))} clips" in out, out)
raw_all = OUT.read_bytes()
code2, out2 = run(ids_given=False)
def without_db_line(text):
    return "\n".join(l for l in text.splitlines() if not l.startswith("database:"))
check("C3b no ids, 2nd run: same file and report; the database line says nothing changed",
      code2 == 0 and OUT.read_bytes() == raw_all and without_db_line(out2) == without_db_line(out)
      and "database: 0 added, 0 changed, 0 removed, 1 unchanged" in out2 and "database: 1 added" in out, out2)
dup = load(CLIPS / "PP-951.json")
dup["clip_id"], dup["duplicate_of"] = "PP-952", "PP-951"
write(CLIPS / "PP-952.json", dup)
code, out = run(ids_given=False)
m = load(OUT)[0]["mentions"] if OUT.exists() and load(OUT) else []
check("C4 no ids: a duplicate_of clip is left out (no extra mention, not counted)",
      code == 0 and f"from {len(list(CLIPS.glob('*.json'))) - 1} clips" in out and all(x["clip_id"] != "PP-952" for x in m), (out, m))
code, out = run("PP-951", "PP-952")
check("C4b a duplicate_of clip given by id is built", code == 0 and any(x["clip_id"] == "PP-952" for x in load(OUT)[0]["mentions"]), out)
(CLIPS / "PP-952.json").unlink()
raw_out = OUT.read_bytes()
FAIL["db"] = True
code, out = run()
FAIL["db"] = False
check("C5 database error: says so, exit 1, file not changed, no crash",
      code == 1 and "Database error" in out and "Stopped the run" in out and "Traceback" not in out
      and OUT.read_bytes() == raw_out, out)
check("C5b stage 6 has no file output left", "save_json" not in vars(s6) and "--output" not in s6.__doc__
      and "final_dataset.json" not in s6.__doc__)
check("C6 no stage 6 command asks for a file path or --places-dir any more",
      "--places-dir" not in s6.__doc__ and "data/clips" not in s6.__doc__ and "*.json" not in s6.__doc__)

# E. build_records: the join on its own, so the review page can preview it without writing the dataset
for f in CLIPS.glob("*.json"):
    f.unlink()
write_places([{"place_id": "tvna_p_0001", "place_name": "Tea Kingdom", "area": "Chamkar Mon"},
              {"place_id": "tvna_p_0002", "place_name": "Brown Coffee", "area": None, "photos": []}])
clip("PP-961", [place(place_id="tvna_p_0001", price_range="$1-3"),
                place(place_id="tvna_p_0002", place_name="Brown Coffee")])
code, out = run()
data = load(OUT) if OUT.exists() else []
clips = FakeClipStore().all()
places = {e["place_id"]: e for e in FakePlaceStore(None).all()}
areas = s6.load_areas(PIPE / "data/reference/areas.json")
before = OUT.read_bytes() if OUT.exists() else b""
records, warnings, no_photo = s6.build_records(clips, places, areas)
check("E1 build_records gives the same records build wrote, and writes nothing",
      code == 0 and records == data and OUT.read_bytes() == before, (records, data))
check("E2 build_records twice: same records, warnings and no_photo",
      s6.build_records(clips, places, areas) == (records, warnings, no_photo))
check("E3 build_records reports the photo-less places separately; build adds the summary line",
      "tvna_p_0002" in no_photo and "1 verified place left out for photos (above)" in out
      and not any("left out for photos (above)" in w for w in warnings), (no_photo, warnings, out))

# F. the table tvna.final_dataset: a full run (no ids) writes it in one go, a second run changes nothing
def clear_clips():
    for f in CLIPS.glob("*.json"):
        f.unlink()

def full_run():
    return run(ids_given=False)

def f_places(**maps):
    """Four published-looking places; the Maps link is filled / null / "" / missing, as the stage-5c files hold it."""
    base = [{"place_id": "tvna_p_0001", "place_name": "Tea Kingdom", "area": "Chamkar Mon", "google_maps_url": "https://maps.app.goo.gl/a"},
            {"place_id": "tvna_p_0002", "place_name": "Brown Coffee", "area": None, "google_maps_url": None},
            {"place_id": "tvna_p_0003", "place_name": "Luv selfie booth", "area": "Toul Kork", "google_maps_url": ""},
            {"place_id": "tvna_p_0004", "place_name": "Fujino", "area": "Boeng Keng Kang"}]
    write_places([e | maps.get(e["place_id"], {}) for e in base])

FINAL.rows.clear(), FINAL.published_at.clear()
FINAL.runs = 0
clear_clips()
f_places()
for n, pid in enumerate(["tvna_p_0001", "tvna_p_0002", "tvna_p_0003", "tvna_p_0004"], 1):
    clip(f"PP-97{n}", [place(place_id=pid, place_name=load(PLACES / f"{pid}.json")["place_name"])], creator=f"@c{n}")
code, out = full_run()
rows1, stamps1, file1 = copy.deepcopy(FINAL.rows), dict(FINAL.published_at), OUT.read_bytes()
check("F1 first run: 4 rows added, the file is still written, output says so",
      code == 0 and sorted(rows1) == [f"tvna_p_000{i}" for i in range(1, 5)] and "database: 4 added, 0 changed, 0 removed, 0 unchanged" in out
      and len(load(OUT)) == 4, out)
row1 = rows1["tvna_p_0001"]
check("F2 a row holds the record: popularity, lists, photo, slim mention",
      row1[1] == "Tea Kingdom" and row1[3] == "https://maps.app.goo.gl/a" and row1[4] == 1
      and row1[10] == [{"url": PHOTO["url"], "source": "Google Maps", "credit": "Dara S."}]
      and row1[11] == [{"clip_id": "PP-971", "speaker_opinion": "Good tea"}], row1)
check("F3 Maps link filled / null / \"\" / missing: filled stays, the other three are null",
      [rows1[f"tvna_p_000{i}"][3] for i in (2, 3, 4)] == [None, None, None])
code, out = full_run()
check("F4 second run: rows and published_at identical, nothing written, file bytes identical",
      code == 0 and FINAL.rows == rows1 and FINAL.published_at == stamps1 and OUT.read_bytes() == file1
      and "database: 0 added, 0 changed, 0 removed, 4 unchanged" in out, out)

# a place no longer published is deleted; the others keep published_at
(CLIPS / "PP-974.json").unlink()
code, out = full_run()
check("F5 a place no longer built is deleted, the rest unchanged",
      code == 0 and sorted(FINAL.rows) == ["tvna_p_0001", "tvna_p_0002", "tvna_p_0003"]
      and all(FINAL.published_at[k] == stamps1[k] for k in FINAL.rows)
      and "0 added, 0 changed, 1 removed, 3 unchanged" in out, out)

# an existing row keeps its 8 team fields: a changed place_name / Maps link in the clips does not rewrite the row
f_places(**{"tvna_p_0002": {"place_name": "Brown Coffee Roasters", "google_maps_url": "https://maps.app.goo.gl/b"}})
clip("PP-972", [place(place_id="tvna_p_0002", place_name="Brown Coffee Roasters")], creator="@c2")
code, out = full_run()
check("F6 team fields kept: the row's place_name and Maps link do not change, published_at does not move",
      code == 0 and FINAL.rows["tvna_p_0002"][1] == "Brown Coffee" and FINAL.rows["tvna_p_0002"][3] is None
      and FINAL.published_at["tvna_p_0002"] == stamps1["tvna_p_0002"]
      and "0 added, 0 changed, 0 removed, 3 unchanged" in out, (out, FINAL.rows["tvna_p_0002"]))

# a refresh field does update the row and move only its published_at; the kept team fields stay
clip("PP-975", [place(place_id="tvna_p_0002", place_name="Brown Coffee Roasters")], creator="@c5")
code, out = full_run()
check("F7 refresh fields updated: popularity rises, only that published_at moves, place_name still kept",
      code == 0 and FINAL.rows["tvna_p_0002"][4] == 2 and FINAL.rows["tvna_p_0002"][1] == "Brown Coffee"
      and FINAL.published_at["tvna_p_0002"] > stamps1["tvna_p_0002"]
      and FINAL.published_at["tvna_p_0001"] == stamps1["tvna_p_0001"]
      and FINAL.published_at["tvna_p_0003"] == stamps1["tvna_p_0003"]
      and "0 added, 1 changed, 0 removed, 2 unchanged" in out, (out, FINAL.rows["tvna_p_0002"]))
code, out = full_run()
check("F8 run again after the refresh: nothing more changes", "0 added, 0 changed, 0 removed, 3 unchanged" in out, out)

# clip ids given: only those clips are published; other places, other clips and old rows stay, nothing is deleted
before, stamps = copy.deepcopy(FINAL.rows), dict(FINAL.published_at)
code, out = run("PP-971", db_line=True)
check("F9 clip ids given: those clips' places are written, the rest of the table is not touched, nothing removed",
      code == 0 and "0 removed" in out and {k: v for k, v in FINAL.rows.items() if k not in ("tvna_p_0001",)}
      == {k: v for k, v in before.items() if k not in ("tvna_p_0001",)}, (out, sorted(FINAL.rows)))
code, out = run("PP-971", db_line=True)
check("F9b the same clip again: nothing changes", code == 0 and "0 added, 0 changed, 0 removed" in out, out)

# a database error while writing: table and file untouched
file_before = OUT.read_bytes()
(CLIPS / "PP-973.json").unlink()
FINAL.error = psycopg.OperationalError("database down")
code, out = full_run()
FINAL.error = None
check("F10 database error in the write: says so, exit 1, table and file not changed",
      code == 1 and "Database error" in out and "Stopped the run" in out and "Traceback" not in out
      and FINAL.rows == before and OUT.read_bytes() == file_before, out)

# every verified place has no photo: stops before touching the table
f_places()
write_places([load(f) | {"photos": []} for f in sorted(PLACES.glob("*.json"))])
file_before = OUT.read_bytes()
code, out = full_run()
check("F11 every verified place has no photo: stops, table and file not changed",
      code == 1 and "Nothing to publish" in out and FINAL.rows == before and OUT.read_bytes() == file_before, out)

# an empty build clears the table
clear_clips()
code, out = full_run()
check("F12 empty build (no clip names a verified place): the table is cleared, the file is []",
      code == 0 and FINAL.rows == {} and FINAL.published_at == {} and load(OUT) == []
      and "0 added, 0 changed, 3 removed, 0 unchanged" in out, out)
code, out = full_run()
check("F13 empty build again: nothing changes", code == 0 and "0 added, 0 changed, 0 removed, 0 unchanged" in out, out)

# G. per-clip publish: only the named clips are published
def mention_ids(place_id):
    return [m["clip_id"] for m in FINAL.rows[place_id][-1]]

FINAL.rows.clear(), FINAL.published_at.clear()
f_places()
clear_clips()
clip("PP-981", [place(place_id="tvna_p_0001")], creator="@a")
clip("PP-982", [place(place_id="tvna_p_0001")], creator="@b")
clip("PP-983", [place(place_id="tvna_p_0002", place_name="Brown Coffee")], creator="@c")
code, out = run("PP-981", db_line=True)
check("G1 one clip named: its place gets a row with only that clip; the other clips are not published",
      code == 0 and sorted(FINAL.rows) == ["tvna_p_0001"] and mention_ids("tvna_p_0001") == ["PP-981"]
      and FINAL.rows["tvna_p_0001"][4] == 1 and "1 added" in out, (out, FINAL.rows))
code, out = run("PP-982", db_line=True)
check("G2 a second clip on the same place is added; the first mention stays, popularity counts both creators",
      code == 0 and mention_ids("tvna_p_0001") == ["PP-981", "PP-982"] and FINAL.rows["tvna_p_0001"][4] == 2
      and "0 added, 1 changed, 0 removed" in out, (out, FINAL.rows))
stamps = dict(FINAL.published_at)
code, out = run("PP-983", db_line=True)
check("G3 a clip on another place: only that row is added, the first row is not touched",
      code == 0 and sorted(FINAL.rows) == ["tvna_p_0001", "tvna_p_0002"] and mention_ids("tvna_p_0002") == ["PP-983"]
      and FINAL.published_at["tvna_p_0001"] == stamps["tvna_p_0001"], (out, FINAL.rows))
clip("PP-984", [place(place_id="tvna_p_0001")], creator="@d")
before, stamps = copy.deepcopy(FINAL.rows), dict(FINAL.published_at)
code, out = run("PP-983", db_line=True)
check("G4 a ready clip that is not named (PP-984) is not published, nothing changes",
      code == 0 and FINAL.rows == before and FINAL.published_at == stamps and "0 added, 0 changed, 0 removed" in out, out)
for status in ("pending", None, "", MISSING):
    clip("PP-981", [place(place_id="tvna_p_0001", verification_status=status)], creator="@a")
    code, out = run("PP-983", db_line=True)
    check(f"G5 clip no longer verified ({status!r}), another clip published: nothing is deleted",
          code == 0 and sorted(FINAL.rows) == ["tvna_p_0001", "tvna_p_0002"] and "0 removed" in out, out)
code, out = run("PP-981", "PP-nope", db_line=True)
check("G6 a bad clip id: stops, table not changed", code == 1 and "Nothing changed" in out and FINAL.rows == before, out)
write_places([load(f) | {"photos": []} for f in sorted(PLACES.glob("*.json"))])
code, out = run("PP-984", db_line=True)
check("G7 the named clip's place has no photo: stops with the photo warning, table not changed",
      code == 1 and "Nothing to publish" in out and FINAL.rows == before, out)

print(f"\n{sum(results)}/{len(results)} passed")
shutil.rmtree(WORK, ignore_errors=True)
sys.exit(0 if all(results) else 1)
