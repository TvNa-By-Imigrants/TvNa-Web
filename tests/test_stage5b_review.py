"""Offline checks for the review page's save logic (tvna_review.save_review): only review fields, empty -> null,
values checked like stage 5b, "verified" only without problems, a file changed meanwhile refused, run twice."""
import copy
import json
import shutil
import sys
import tempfile
import threading
import time
from pathlib import Path

PIPE = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(PIPE))
import tvna_review as tr  # noqa: E402
from tvna_common import load_areas  # noqa: E402

WORK = Path(tempfile.mkdtemp(prefix="tvna-test-"))
AREAS = load_areas(PIPE / "data/reference/areas.json")
DATA_BEFORE = {p: p.stat().st_mtime_ns for p in (PIPE / "data").rglob("*") if p.is_file()}

results = []
def check(name, cond, detail=""):
    results.append(bool(cond))
    print(("PASS " if cond else "FAIL ") + name + ("" if cond else f"\n     {detail}"))

def place(**over):
    p = json.loads((PIPE / "templates/tvna_clip_place_template.json").read_text(encoding="utf-8"))
    p.update(place_name="Hanjan Coffee", place_name_alt=["Hanjang Coffee & Eatery"], category="restaurant",
             speaker_opinion="Great Korean food.", completeness=0.67, missing_fields=["area"],
             verification_status="needs_review", flags=["name_from_caption"],
             confidence={"place_name": "high", "category": "high", "price_range": None, "area": None})
    p.update(over)
    return p

DEFAULT = object()

def clip_file(name="PP-002", places=DEFAULT):
    c = json.loads((PIPE / "templates/tvna_clip_template.json").read_text(encoding="utf-8"))
    c["clip_id"] = name
    c["fields"] = [place(), place(place_name="Second Place", place_name_alt=[])] if places is DEFAULT else places
    path = WORK / f"{name}.json"
    path.write_text(json.dumps(c, ensure_ascii=False, indent=2), encoding="utf-8")
    return path

def version(path):
    return tr.file_version(Path(path).read_bytes())

def load(path):
    return json.loads(Path(path).read_text(encoding="utf-8"))

def save(path, number, changes, ver=None):
    """(result, error message)"""
    try:
        return tr.save_review(path, number, changes, version(path) if ver is None else ver, AREAS), ""
    except tr.ReviewError as e:
        return None, str(e)

# 1. text fields: trimmed, empty or only spaces -> null
p = clip_file()
res, err = save(p, 1, {"place_name": "  Hanjan Coffee  ", "sub_category": "", "price_range": "   ",
                       "cleaner_note": "Checked the menu", "notes": None})
e = load(p)["fields"][0]
check("1 text: trimmed; \"\" / spaces / null -> null", not err and res["saved"] and e["place_name"] == "Hanjan Coffee"
      and e["sub_category"] is None and e["price_range"] is None and e["cleaner_note"] == "Checked the menu"
      and e["notes"] is None, (err, e))
check("1 the answer has the new version of the file and the saved place",
      res and res["version"] == version(p) and res["place"] == e, res)

# 2. lists: blanks and repeats (capitals, spaces) dropped; empty -> the template's empty value
res, err = save(p, 1, {"place_name_alt": [" Hanjang Coffee & Eatery ", "", "  ", "hanjang coffee & eatery", "한잔"],
                       "menu_items": ["Kimbap", "kimbap ", "Tteokbokki"]})
e = load(p)["fields"][0]
check("2 lists: trimmed, no blanks, no repeats", not err and e["place_name_alt"] == ["Hanjang Coffee & Eatery", "한잔"]
      and e["menu_items"] == ["Kimbap", "Tteokbokki"], (err, e))
res, err = save(p, 1, {"place_name_alt": [], "menu_items": [""]})
e = load(p)["fields"][0]
check("2 empty lists: place_name_alt -> [], menu_items -> null (as the template)",
      not err and e["place_name_alt"] == [] and e["menu_items"] is None, (err, e))
res, err = save(p, 1, {"place_name_alt": None, "menu_items": None})
e = load(p)["fields"][0]
check("2 lists sent as null: the same empty values", not err and e["place_name_alt"] == [] and e["menu_items"] is None, e)

# 3. choices
res, err = save(p, 1, {"area": " chamkar mon ", "category": "cafe"})
e = load(p)["fields"][0]
check("3 district written another way -> the exact name from areas.json; category from the list",
      not err and e["area"] == "Chamkar Mon" and e["category"] == "cafe", (err, e))
khmer = next(a for a in AREAS if a["district"] == "Tuol Kouk")["district_km"]
res, err = save(p, 1, {"area": khmer})
check("3 a Khmer district name -> the English name", not err and load(p)["fields"][0]["area"] == "Tuol Kouk", err)
res, err = save(p, 1, {"area": "", "category": ""})
e = load(p)["fields"][0]
check('3 area "" and category "" -> null', not err and e["area"] is None and e["category"] is None, (err, e))
raw = p.read_bytes()
for changes, wanted in [({"area": "BKK1"}, "is not one of the 14 districts"), ({"area": ["Daun Penh"]}, "is not one of"),
                        ({"category": "coffee"}, "is not in the category list"),
                        ({"verification_status": "verfied"}, "is not a status"),
                        ({"verification_status": None}, "is not a status"),
                        ({"verification_status": ""}, "is not a status")]:
    res, err = save(p, 1, changes)
    check(f"3 refused: {changes}; nothing saved", wanted in err and p.read_bytes() == raw, err)

# 4. only review fields
for changes in [{"place_id": "tvna_p_0001"}, {"completeness": 1.0}, {"missing_fields": []}, {"flags": []},
                {"confidence": {}}, {"evidence_text": "x"}, {"Place_Name": "x"}, {"place_name": "ok", "flags": []}]:
    res, err = save(p, 1, changes)
    check(f"4 not a review field, refused (all or nothing): {list(changes)}", "can't be changed here" in err
          and p.read_bytes() == raw, err)
for changes, wanted in [({"place_name": 5}, "must be text"), ({"cleaned_by": ["Dara"]}, "must be text"),
                        ({"place_name_alt": "Hanjang"}, "must be a list"), ({"menu_items": ["ok", 3]}, "must be a list")]:
    res, err = save(p, 1, changes)
    check(f"4 wrong kind of value refused: {changes}", wanted in err and p.read_bytes() == raw, err)
res, err = save(p, 1, ["place_name", "x"])
check("4 changes that are not {...}: refused", "The changes must be {" in err and p.read_bytes() == raw, err)

# 5. only the chosen place and fields change
before = load(p)
res, err = save(p, 2, {"place_name": "Second Place Cafe"})
after = load(p)
check("5 place 2 saved; place 1 and the rest of the clip unchanged",
      not err and after["fields"][1]["place_name"] == "Second Place Cafe" and after["fields"][0] == before["fields"][0]
      and {k: v for k, v in after.items() if k != "fields"} == {k: v for k, v in before.items() if k != "fields"}, err)
check("5 fields not sent stay exactly as they were (flags, confidence, segment_ids …)",
      {k: v for k, v in after["fields"][1].items() if k != "place_name"}
      == {k: v for k, v in before["fields"][1].items() if k != "place_name"}, after["fields"][1])
raw = p.read_bytes()
for bad in [0, 3, -1, True, "1", None, 1.0]:
    res, err = save(p, bad, {"place_name": "x"})
    check(f"5 place number {bad!r}: there is no such place, nothing saved", "There is no place" in err
          and p.read_bytes() == raw, err)

# 6. verified only without problems
p = clip_file("PP-005")
raw = p.read_bytes()
res, err = save(p, 1, {"verification_status": "verified"})
check("6 verified with no district, Maps link or name in cleaned_by: refused, says what is missing",
      "Can't verify yet" in err and "area is empty" in err and "google_maps_url is empty" in err
      and "cleaned_by is empty" in err and p.read_bytes() == raw, err)
res, err = save(p, 1, {"verification_status": "verified", "area": "Prampi Makara", "cleaned_by": "Dara",
                       "google_maps_url": "https://example.com/cafe"})
check("6 verified with a link that isn't Google Maps: refused", "not a Google Maps link" in err and p.read_bytes() == raw, err)
full = {"verification_status": "verified", "area": "Prampi Makara", "cleaned_by": "Dara",
        "google_maps_url": "https://maps.app.goo.gl/83k2NQZKFZm3d2Dj8"}
res, err = save(p, 1, full)
check("6 verified with everything: saved, no problems", not err and res["saved"] and res["problems"] == []
      and load(p)["fields"][0]["verification_status"] == "verified", (err, res))

# 7. a draft with a problem is saved, and the problem is returned for the page to show
p = clip_file("PP-003")
res, err = save(p, 1, {"cleaned_by": "Dara"})
check("7 not verified yet (needs_review + name, no note): saved, the 5b problem returned",
      not err and res["saved"] and load(p)["fields"][0]["cleaned_by"] == "Dara"
      and any("cleaned_by is filled but the status is still needs_review" in x for x in res["problems"]), (err, res))
res, err = save(p, 1, {"verification_status": "rejected", "cleaner_note": "Not in Phnom Penh"})
check("7 rejected with a note: saved", not err and load(p)["fields"][0]["verification_status"] == "rejected", err)

# 8. a file changed since it was opened
p = clip_file("PP-004")
old = version(p)
res, err = save(p, 1, {"place_name": "First Save"})
raw = p.read_bytes()
res2, err2 = save(p, 1, {"place_name": "Second Save"}, ver=old)
check("8 saved with an old version (someone saved meanwhile): refused, their save kept",
      "changed since you opened it" in err2 and p.read_bytes() == raw and load(p)["fields"][0]["place_name"] == "First Save",
      err2)
p.write_text(p.read_text(encoding="utf-8") + "\n", encoding="utf-8")
res3, err3 = save(p, 1, {"place_name": "x"}, ver=res["version"])
check("8 file changed by git pull (any byte): refused", "changed since you opened it" in err3, err3)
res4, err4 = save(p, 1, {"place_name": "x"}, ver="")
check("8 no version sent: refused", "changed since you opened it" in err4, err4)

# R. run twice: the same changes again write nothing
p = clip_file("PP-007")
changes = {"place_name": "Beans Barley", "area": "Prampi Makara", "place_name_alt": ["Beans Bali", "Beans and Barley"]}
res, err = save(p, 1, changes)
raw, mtime = p.read_bytes(), p.stat().st_mtime_ns
res2, err2 = save(p, 1, copy.deepcopy(changes))
check("R the same save twice: 2nd writes nothing, same version", not err2 and res2["saved"] is False
      and p.read_bytes() == raw and p.stat().st_mtime_ns == mtime and res2["version"] == res["version"], (err2, res2))
res3, err3 = save(p, 1, {"place_name": " Beans Barley ", "area": "prampi makara",
                         "place_name_alt": [" Beans Bali", "Beans and Barley ", "beans bali"]})
check("R the same values typed another way (spaces, capitals, a repeat): nothing written",
      not err3 and res3["saved"] is False and p.read_bytes() == raw, (err3, res3))
p2 = clip_file("PP-008")
res, err = save(p2, 1, {"place_name": "x"})
res, err = save(p2, 1, {"place_name": "ហាងកាហ្វេ"})
check("R saved file keeps the project's JSON style (2 spaces, Khmer as letters, as save_json writes it)",
      p2.read_text(encoding="utf-8") == json.dumps(load(p2), ensure_ascii=False, indent=2) and "ហាងកាហ្វេ" in p2.read_text(encoding="utf-8"),
      p2.read_text(encoding="utf-8")[:80])

# G. fixes from the code review
p = clip_file("PP-020")
res, err = save(p, 1, {"place_name": "N/A", "sub_category": " nothing ", "notes": "Unknown",
                       "place_name_alt": ["n/a", "Hanjang", "-"], "area": "none", "category": "N/A"})
e = load(p)["fields"][0]
check('G1 placeholders ("N/A", "nothing", "Unknown", "-", "none") -> null, never saved as text',
      not err and e["place_name"] is None and e["sub_category"] is None and e["notes"] is None
      and e["place_name_alt"] == ["Hanjang"] and e["area"] is None and e["category"] is None, (err, e))
for status in ["auto_added"]:
    raw = p.read_bytes()
    res, err = save(p, 1, {"verification_status": status})
    check("G2 a person can't set auto_added (stage 4's label)", "is not a status" in err and p.read_bytes() == raw, err)
q = place(verification_status=None, area="BKK1", category="coffee")
p = clip_file("PP-021", places=[q])
res, err = save(p, 1, {"verification_status": None, "area": "BKK1", "category": "coffee", "notes": "seen"})
check("G3 values sent back unchanged are kept, even null status or a typo (the page sends the whole form)",
      not err and res["saved"] and load(p)["fields"][0]["notes"] == "seen"
      and load(p)["fields"][0]["verification_status"] is None and load(p)["fields"][0]["area"] == "BKK1", (err, res))
res, err = save(p, 1, {"verification_status": "auto_added", "area": "BKK2"})
check("G3 a changed value is still checked", "is not a status" in err or "is not one of the 14" in err, err)
q = place()
del q["notes"], q["cleaner_note"], q["price_range"]
q["sub_category"] = ""
p = clip_file("PP-022", places=[q])
raw = p.read_bytes()
res, err = save(p, 1, {"notes": None, "cleaner_note": "", "price_range": "  "})
check('G4 missing keys sent as null / "" / spaces: nothing written (missing = null)',
      not err and res["saved"] is False and p.read_bytes() == raw and "notes" not in load(p)["fields"][0], (err, res))
res, err = save(p, 1, {"sub_category": ""})
check('G4 "" already in the file, sent back as "": kept as it is, nothing written', not err and res["saved"] is False
      and p.read_bytes() == raw, (err, res))
res, err = save(p, 1, {"sub_category": None})
check('G4 "" in the file, changed to null: saved as null (fixes the file)', not err and res["saved"]
      and load(p)["fields"][0]["sub_category"] is None, (err, res))
q = place(verification_status="verified", area="Prampi Makara", cleaned_by="Dara",
          google_maps_url="https://maps.app.goo.gl/83k2NQZKFZm3d2Dj8", missing_fields=["area", "x"])
p = clip_file("PP-023", places=[q])
raw = p.read_bytes()
res, err = save(p, 1, {"notes": "small fix"})
check("G5 a verified place with a problem: an edit is refused with its own message (not 'Can't verify yet')",
      "This place is verified, but it would have problems" in err and "Can't verify yet" not in err
      and p.read_bytes() == raw, err)
p = clip_file("PP-024")
ver = version(p)
real_save = tr.save_json
def slow_save(path, data):
    time.sleep(0.3)
    real_save(path, data)
tr.save_json = slow_save
answers = []
threads = [threading.Thread(target=lambda n=n: answers.append(save(p, 1, {"place_name": n}, ver=ver)))
           for n in ("From A", "From B")]
for th in threads:
    th.start()
for th in threads:
    th.join()
tr.save_json = real_save
ok = [r for r, e in answers if r]
refused = [e for r, e in answers if "changed since you opened it" in e]
check("G6 two saves at the same moment with the same version: one saved, the other refused (no silent overwrite)",
      len(ok) == 1 and len(refused) == 1 and load(p)["fields"][0]["place_name"] == ok[0]["place"]["place_name"]
      and ok[0]["version"] == version(p), answers)

pf = WORK / "tvna_p_lock.json"
tr.save_json(pf, {"place_id": "tvna_p_lock", "photos": []})
raw = pf.read_bytes()
tr.save_json = slow_save
answers = []
def add_one(n):
    try:
        tr.save_place(pf, raw, {"place_id": "tvna_p_lock", "photos": [{"url": n}]})
        answers.append("saved")
    except Exception as e:
        answers.append(repr(e))
threads = [threading.Thread(target=add_one, args=(n,)) for n in ("https://a.jpg", "https://b.jpg")]
for th in threads:
    th.start()
for th in threads:
    th.join()
tr.save_json = real_save
check("G7 two photo saves at the same moment: one saved, the other refused",
      answers.count("saved") == 1 and len(answers) == 2 and "PhotoError" in answers[1 - answers.index("saved")]
      and len(load(pf)["photos"]) == 1, answers)

# F. clip files that can't be reviewed
bad = WORK / "PP-009.json"
bad.write_text('{"clip_id": "PP-009",}', encoding="utf-8")
res, err = save(bad, 1, {"place_name": "x"}, ver=version(bad))
check("F broken JSON: says which file, nothing saved", "Can't read" in err and "PP-009.json" in err, err)
for fields in [None, "", {}]:
    p = clip_file("PP-010", places=fields)
    res, err = save(p, 1, {"place_name": "x"})
    check(f"F fields {fields!r} (stage 4 not run): says no places yet", "has no places yet" in err, err)
p = clip_file("PP-011", places=["not a place"])
res, err = save(p, 1, {"place_name": "x"})
check("F a place that is not {...}: refused", "There is no place 1" in err, err)
res, err = save(WORK / "missing.json", 1, {}, ver="x")
check("F a file that isn't there: can't read it", "Can't read" in err, err)

check("no half-written (.part) file left", not list(WORK.rglob("*.part")))
check("data/ not touched", {q: q.stat().st_mtime_ns for q in (PIPE / "data").rglob("*") if q.is_file()} == DATA_BEFORE)

print(f"\n{sum(results)}/{len(results)} passed")
shutil.rmtree(WORK, ignore_errors=True)
sys.exit(0 if all(results) else 1)
