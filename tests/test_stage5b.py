"""Offline checks for stage5b_validate_clips.py with a fake store: every mistake it must catch, every kind of value
(filled, null, "", missing), bad ids, read-only, run twice."""
import contextlib
import copy
import io
import json
import sys
import traceback
from pathlib import Path

import psycopg

PIPE = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(PIPE))
import tvna.db.store as db_store  # noqa: E402
import tvna.stages.stage5b_validate_clips as s5b  # noqa: E402

MISSING = object()

class FakeStore:
    def __init__(self):
        self.clips, self.saves, self.fail = {}, 0, False

    def get(self, clip_id):
        return copy.deepcopy(self.clips.get(clip_id))

    def all(self):
        if self.fail:
            raise psycopg.OperationalError("database down")
        return [copy.deepcopy(c) for _, c in sorted(self.clips.items())]

    def save(self, clip):
        self.saves += 1
        self.clips[clip["clip_id"]] = copy.deepcopy(clip)

STORE = FakeStore()

class FakeConn:
    autocommit = False

    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False

db_store.DbStore = lambda conn: STORE
s5b.connect_db = lambda: FakeConn()

results = []
def check(name, cond, detail=""):
    results.append(cond)
    print(("PASS " if cond else "FAIL ") + name + ("" if cond else f"\n     {detail}"))

def load(p):
    return json.loads(Path(p).read_text(encoding="utf-8"))

def good_place(**changes):
    """A verified place with no problems; changes set fields (MISSING deletes the key)."""
    p = load(PIPE / "templates/tvna_clip_place_template.json")
    p.update(place_name="Beans Barley", category="cafe", area="Prampi Makara", speaker_opinion="Good coffee.",
             google_maps_url="https://www.google.com/maps/place/Beans/@11.5,104.9,14z/data=!4m6!3m5!1s0x3109514b45efb075:0x7d368129ef112630", completeness=1.0, missing_fields=[],
             verification_status="verified", cleaned_by="panha", cleaner_note=None, notes=None)
    for key, value in changes.items():
        if value is MISSING:
            p.pop(key, None)
        else:
            p[key] = value
    return p

def clip_file(name, places=MISSING, **over):
    """Put a clip in the fake store (places MISSING = no "fields" key); returns its id."""
    c = load(PIPE / "templates/tvna_clip_template.json")
    c["clip_id"] = name
    if places is MISSING:
        del c["fields"]
    else:
        c["fields"] = places
    c.update(over)
    STORE.clips[name] = c
    return name

def run(*paths):
    sys.argv = ["stage5b_validate_clips.py", *paths]
    out, code = io.StringIO(), 0
    with contextlib.redirect_stdout(out), contextlib.redirect_stderr(out):
        try:
            s5b.main()
        except SystemExit as e:
            code = 0 if e.code is None else e.code if isinstance(e.code, int) else 1
            if not isinstance(e.code, int) and e.code is not None:
                out.write(str(e.code))
        except Exception:
            code = "CRASH"
            out.write(traceback.format_exc())
    return code, out.getvalue()

def one(place, name="PP-001"):
    """Run on a single clip with one place; returns (exit code, output)."""
    return run(clip_file(name, [place]))

# 1. a correct verified place
code, out = one(good_place())
check("1 correct verified place: ready, no problems, exit 0, says the 5c command",
      code == 0 and "problems (0)" in out and "ready (1)" in out and 'PP-001  "Beans Barley"' in out
      and "Next: python -m tvna.stages.stage5c_match_places" in out, out)
for url in ["https://www.google.com/maps/place/Beans/@11.5,104.9/data=!3m5!1s0x3109514b45efb075:0x7d368129ef112630",
            "https://google.com/maps?cid=123", "https://maps.google.com/?cid=1",
            "https://maps.google.com/?ftid=0x3109514b45efb075:0x7d368129ef112630"]:
    code, out = one(good_place(google_maps_url=url))
    check(f"1 Maps link with a place code accepted: {url}", code == 0 and "ready (1)" in out, out)
for url in ["https://maps.app.goo.gl/abc", "https://goo.gl/maps/xyz", "https://www.google.com/maps/place/Beans/@11.5,104.9"]:
    code, out = one(good_place(google_maps_url=url))
    check(f"1 Google link rule: link with no place code is a problem: {url}",
          code == 1 and "google_maps_url has no place code" in out and "Google link rule" in out, out)
code, out = one(good_place(area="ប្រាំពីរមករា"))
check("1 Khmer district name accepted", code == 0 and "ready (1)" in out, out)

# 2. status: typo, null, "", missing, not text
code, out = one(good_place(verification_status="verfied"))
check('2 status "verfied": problem, suggests "verified", exit 1, says nothing was changed',
      code == 1 and 'verification_status "verfied" is not a status' in out and 'Did you mean "verified"?' in out
      and "Nothing was changed" in out and "ready (0)" in out, out)
for kind, value in [("null", None), ('""', ""), ("missing", MISSING), ("a number", 5), ("Verified", "Verified")]:
    code, out = one(good_place(verification_status=value))
    check(f"2 status {kind}: problem, no crash", code == 1 and "is not a status" in out, out)

# 3. text that should be null
for value in ["nothing", "", "N/A", " none ", "Unknown", "null", "-"]:
    code, out = one(good_place(notes=value))
    check(f"3 notes {value!r}: write null", code == 1 and "notes: write null, not" in out, out)
code, out = one(good_place(menu_items=["Latte", ""]))
check('3 "" inside a list (menu_items): write null', code == 1 and "menu_items: write null" in out, out)
code, out = one(good_place(cleaner_note=""))
check('3 cleaner_note "": write null', code == 1 and "cleaner_note: write null" in out, out)
code, out = one(good_place(notes="Opens late on weekends", speaker_opinion="Nothing special, but cheap."))
check("3 real text that starts with 'nothing' or mentions it: fine", code == 0, out)

# 4. area
code, out = one(good_place(area="7 Makara"))
check('4 area "7 Makara": not a district, suggests "Prampi Makara"',
      code == 1 and 'area "7 Makara" is not one of the 14 districts' in out and 'Did you mean "Prampi Makara"?' in out, out)
code, out = one(good_place(area=["Prampi Makara"]))
check('4 area as a list: problem, says write the district as text',
      code == 1 and 'area must be one district as text, e.g. "Prampi Makara", not a list' in out, out)
for bad in (7, {"district": "Prampi Makara"}, ["Prampi Makara", 7], []):
    code, out = one(good_place(area=bad))
    check(f"4 area {bad!r}: not one district as text, problem",
          code == 1 and "area must be one district as text" in out, out)
code, out = one(good_place(area=""))
check('4 area "": write null', code == 1 and 'area: write null, not ""' in out, out)
code, out = one(good_place(area="Boeung Keng Kang"))
check("4 area misspelled district: problem + suggestion",
      code == 1 and 'Did you mean "Boeng Keng Kang"?' in out, out)
code, out = one(good_place(area=["7 Makara"]))
check('4 area ["7 Makara"]: the example is a real district, not "7 Makara"',
      code == 1 and 'e.g. "Prampi Makara", not a list' in out and 'e.g. "7 Makara"' not in out, out)
code, out = one(good_place(area=["Prampi Makara", "Daun Penh"]))
check("4 two districts (branches): problem, one district for now (Capstone 2)",
      code == 1 and 'e.g. "Prampi Makara", not a list (one district per place; branches: Capstone 2)' in out, out)

# 5. category, Maps link, missing_fields
code, out = one(good_place(category="Cafe"))
check('5 category "Cafe": not in the list, suggests "cafe"', code == 1 and 'Did you mean "cafe"?' in out, out)
for value, label in [(None, "null"), ([], "[]"), ("cafe", "old single text"), (["cafe", "bar"], "list")]:
    code, out = one(good_place(category=value))
    check(f"5 category {label}: fine", code == 0, out)
code, out = one(good_place(category=""))
check('5 category "": a problem, write null', code == 1 and 'category: write null, not ""' in out, out)
code, out = one(good_place(category=["cafe", "Bar"]))
check('5 category list with one bad item: that item named, suggests "bar"',
      code == 1 and 'category "Bar"' in out and 'Did you mean "bar"?' in out, out)
code, out = one(good_place(category=MISSING))
check("5 category missing key: fine", code == 0, out)
for url in ["https://www.youtube.com/watch?v=1", "maps.app.goo.gl/abc", "https://www.google.com/search?q=cafe",
            "https://example.com/maps/place/x", "ftp://maps.app.goo.gl/abc"]:
    code, out = one(good_place(google_maps_url=url))
    check(f"5 not a Maps link ({url}): problem", code == 1 and "is not a Google Maps link" in out, out)
code, out = one(good_place(completeness=0.67, missing_fields=[]))
check("5 missing_fields edited to [] while completeness is 0.67: problem",
      code == 1 and "doesn't match completeness 0.67" in out, out)
code, out = one(good_place(completeness=0.67, missing_fields=["area"]))
check("5 missing_fields matches completeness: fine", code == 0, out)
code, out = one(good_place(completeness=MISSING, missing_fields=MISSING))
check("5 completeness and missing_fields missing: no crash, fine", code == 0, out)

# 6. verified needs name, reviewer, district, Maps link (null, "", missing)
for field, words in [("place_name", "place_name is empty"), ("cleaned_by", "cleaned_by is empty"),
                     ("area", "area is empty"), ("google_maps_url", "google_maps_url is empty")]:
    for kind, value in [("null", None), ("missing", MISSING)] + ([("[]", [])] if field == "area" else []):
        code, out = one(good_place(**{field: value}))
        check(f"6 verified, {field} {kind}: problem", code == 1 and f"verified, but {words}" in out, out)
code, out = one(good_place(area=None))
check("6 verified with no district: says keep needs_review if not found on Maps",
      "Keep needs_review (team rule)" in out, out)

# 7. waiting places: to review, with what is left
code, out = one(good_place(verification_status="needs_review", area=None, google_maps_url=None, cleaned_by=None,
                           completeness=0.67, missing_fields=["area"], flags=["name_from_caption"]))
check("7 needs_review: to review, lists what to fill and the flags, exit 0",
      code == 0 and "to review (1)" in out
      and "(needs_review): fill area, google_maps_url; check flags: name_from_caption" in out, out)
code, out = one(good_place(verification_status="auto_added", flags=[], cleaned_by=None))
check("7 auto_added with district and Maps link: to review, says what to do next",
      code == 0 and '(auto_added): district and Maps link filled: check it, then your name in cleaned_by and "verified"' in out, out)
code, out = one(good_place(verification_status="needs_review", area=None, google_maps_url=None,
                           completeness=0.67, missing_fields=["area"], cleaner_note=None))
check("7 cleaned_by filled, still needs_review, no cleaner_note: problem (held back without a reason?)",
      code == 1 and "say why in cleaner_note" in out, out)
code, out = one(good_place(verification_status="needs_review", area=None, google_maps_url=None,
                           completeness=0.67, missing_fields=["area"], cleaner_note="Not found on Google Maps"))
check("7 held back with a cleaner_note: to review, shows the reason",
      code == 0 and "held back: Not found on Google Maps" in out, out)

# 8. rejected places are counted, not listed
code, out = one(good_place(verification_status="rejected", place_name=None, area=None, google_maps_url=None,
                           cleaned_by=None, completeness=0.0, missing_fields=["place_name", "area", "speaker_opinion"]))
check("8 rejected: counted, not a problem", code == 0 and "rejected (1)" in out and "problems (0)" in out, out)

# 9. clips: fields null / missing / [] / not a list, a place not an object, a bad id, a missing clip, all clips
STORE.clips.clear()
ids = [clip_file("PP-001", None), clip_file("PP-002"), clip_file("PP-003", []), clip_file("PP-004", "x"),
       clip_file("PP-005", ["x"]), clip_file("PP-008", [good_place()])]
before, saves = copy.deepcopy(STORE.clips), STORE.saves
code, out = run(*ids)
check("9 fields null or missing: 'not at stage 4 yet (2 clips)'; [] is fine", "not at stage 4 yet (2 clips)" in out, out)
check("9 fields not a list / a place not an object: problems, no crash",
      code == 1 and "PP-004\n    - fields must be a list" in out and "PP-005\n    - a place in fields is not an object" in out, out)
check("9 read-only: nothing saved, no clip changed", STORE.saves == saves and STORE.clips == before, out)
code2, out2 = run(*ids)
check("9 run twice: same output, still nothing changed", (code2, out2) == (code, out) and STORE.clips == before, out2)
code, out = run()
check("9 no ids: every clip in the store is checked", code == 1 and "ready (1)" in out and "not at stage 4 yet (2 clips)" in out
      and "PP-004" in out, out)
code, out = run("PP-099", "PP-008")
check("9 a clip that is not in the store: problem, the rest still checked",
      code == 1 and "PP-099\n    - No clip PP-099 in the database" in out and "ready (1)" in out, out)
code, out = run("clips/PP-008.json")
check("9 a path instead of an id: problem says what an id looks like", code == 1 and "is not like PP-001" in out, out)
STORE.fail = True
code, out = run()
check("9 database down: clear message, no traceback", code == 1 and "Database error: database down" in out
      and "Stopped the run." in out, out)
STORE.fail = False
STORE.clips.clear()
code, out = run()
check("9 empty database: nothing to check, exit 0", code == 0 and "problems (0)" in out and "ready (0)" in out, out)

# T. a number, true/false or {...} where text belongs (stage 6 would show it wrong)
for key, value, words in [("price_range", 5, 'price_range: write text in quotes, e.g. "5", not 5'),
                          ("opening_hours", 7.5, 'opening_hours: write text in quotes, e.g. "7.5", not 7.5'),
                          ("place_id", 1, 'place_id: write text in quotes, e.g. "1", not 1'),
                          ("cleaned_by", True, 'cleaned_by: write text in quotes, e.g. "…", not true'),
                          ("notes", {"a": 1}, "notes: write text in quotes"),
                          ("menu_items", ["milk tea", 2], 'menu_items: write text in quotes, e.g. ["milk tea", "2"], not ["milk tea", 2]'),
                          ("place_name_alt", [None], "place_name_alt: write text in quotes")]:
    code, out = one(good_place(**{key: value}))
    check(f"T {key} = {json.dumps(value)}: problem, says to write text", code == 1 and words in out, out)
code, out = one(good_place(opening_hours=["Mon-Fri 7-21", "Sat 8-20"]))
check("T opening_hours as a list of texts: says write one text, with the joined text as the example",
      code == 1 and 'opening_hours: write one text, not a list, e.g. "Mon-Fri 7-21; Sat 8-20"' in out
      and "write text in quotes" not in out, out)
for value in [None, MISSING, "$5", ["milk tea"], "milk tea", []]:
    text_value = value if not isinstance(value, list) else "$5"
    code, out = one(good_place(price_range=text_value, menu_items=value, place_name_alt=value))
    shown = "missing" if value is MISSING else json.dumps(value)
    check(f"T text / null / missing ({shown}): no 'write text' problem", "write text in quotes" not in out, out)

print(f"\n{sum(results)}/{len(results)} passed")
sys.exit(0 if all(results) else 1)
