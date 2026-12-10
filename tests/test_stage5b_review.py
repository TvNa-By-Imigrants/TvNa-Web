"""Offline checks for the review page's save logic (tvna_review.save_review) on a fake clip store: only review
fields, empty -> null, values checked like stage 5b, "verified" only without problems, run twice writes nothing.
(The "changed meanwhile" 409 and two saves at once are checked in test_stage5b_app.py.)"""
import copy
import json
import sys
from pathlib import Path

PIPE = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(PIPE))
sys.path.insert(0, str(PIPE / "tests"))
import tvna.review as tr  # noqa: E402
from fake_stores import FakeClipStore, StoredClip  # noqa: E402
from tvna.common import load_areas  # noqa: E402

STORE = FakeClipStore()
SAVES = []
real_save = STORE.save
STORE.save = lambda clip: (SAVES.append(clip["clip_id"]), real_save(clip))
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
    real_save(c)
    return StoredClip(STORE, name)

def version(stored):
    return tr.clip_version(STORE.get(stored.clip_id))

def load(stored):
    return STORE.get(stored.clip_id)

def save(stored, number, changes):
    """(result, error message)"""
    try:
        return tr.save_review(STORE, STORE.get_for_edit(stored.clip_id), number, changes, AREAS), ""
    except tr.ReviewError as e:
        return None, str(e)

# 1. text fields: trimmed, empty or only spaces -> null
p = clip_file()
res, err = save(p, 1, {"place_name": "  Hanjan Coffee  ", "price_range": "   ",
                       "cleaner_note": "Checked the menu", "notes": None})
e = load(p)["fields"][0]
check("1 text: trimmed; \"\" / spaces / null -> null", not err and res["saved"] and e["place_name"] == "Hanjan Coffee"
      and "sub_category" not in e and e["price_range"] is None and e["cleaner_note"] == "Checked the menu"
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
check("3 district written another way -> the exact name from areas.json; one old text -> a one-item list",
      not err and e["area"] == "Chamkar Mon" and e["category"] == ["cafe"], (err, e))
res, err = save(p, 1, {"category": [" cafe ", "bar", "cafe", "", "N/A"]})
check("3 category list: trimmed, repeats and blanks dropped",
      not err and load(p)["fields"][0]["category"] == ["cafe", "bar"], err)
raw = p.read_bytes()
res, err = save(p, 1, {"category": ["cafe", "bar"]})
check("3 the same category list again: nothing written", not err and res["saved"] is False and p.read_bytes() == raw, err)
for bad in (["cafe", "coffee"], [5], "coffee"):
    res, err = save(p, 1, {"category": bad})
    check(f"3 category {bad}: refused, nothing saved", "is not in the category list" in err and p.read_bytes() == raw, err)
res, err = save(p, 1, {"sub_category": "tea"})
check("3 sub_category is gone: can't be changed", "can't be changed here" in err and p.read_bytes() == raw, err)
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
        "google_maps_url": "https://www.google.com/maps/place/Beans/@11.5,104.9,14z/data=!4m6!3m5!1s0x3109514b45efb075:0x7d368129ef112630"}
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

# R. run twice: the same changes again write nothing
p = clip_file("PP-007")
changes = {"place_name": "Beans Barley", "area": "Prampi Makara", "place_name_alt": ["Beans Bali", "Beans and Barley"]}
res, err = save(p, 1, changes)
raw, saves = p.read_bytes(), len(SAVES)
res2, err2 = save(p, 1, copy.deepcopy(changes))
check("R the same save twice: 2nd writes nothing (no store save), same version", not err2 and res2["saved"] is False
      and p.read_bytes() == raw and len(SAVES) == saves and res2["version"] == res["version"], (err2, res2))
res3, err3 = save(p, 1, {"place_name": " Beans Barley ", "area": "prampi makara",
                         "place_name_alt": [" Beans Bali", "Beans and Barley ", "beans bali"]})
check("R the same values typed another way (spaces, capitals, a repeat): nothing written",
      not err3 and res3["saved"] is False and p.read_bytes() == raw, (err3, res3))
# G. fixes from the code review
p = clip_file("PP-020")
res, err = save(p, 1, {"place_name": "N/A", "notes": "Unknown",
                       "place_name_alt": ["n/a", "Hanjang", "-"], "area": "none", "category": "N/A"})
e = load(p)["fields"][0]
check('G1 placeholders ("N/A", "nothing", "Unknown", "-", "none") -> null, never saved as text',
      not err and e["place_name"] is None and e["notes"] is None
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
q["opening_hours"] = ""
p = clip_file("PP-022", places=[q])
raw = p.read_bytes()
res, err = save(p, 1, {"notes": None, "cleaner_note": "", "price_range": "  "})
check('G4 missing keys sent as null / "" / spaces: nothing written (missing = null)',
      not err and res["saved"] is False and p.read_bytes() == raw and "notes" not in load(p)["fields"][0], (err, res))
res, err = save(p, 1, {"opening_hours": ""})
check('G4 "" already in the file, sent back as "": kept as it is, nothing written', not err and res["saved"] is False
      and p.read_bytes() == raw, (err, res))
res, err = save(p, 1, {"opening_hours": None})
check('G4 "" in the file, changed to null: saved as null (fixes the file)', not err and res["saved"]
      and load(p)["fields"][0]["opening_hours"] is None, (err, res))
q = place(verification_status="verified", area="Prampi Makara", cleaned_by="Dara",
          google_maps_url="https://www.google.com/maps/place/Beans/@11.5,104.9,14z/data=!4m6!3m5!1s0x3109514b45efb075:0x7d368129ef112630", missing_fields=["area", "x"])
p = clip_file("PP-023", places=[q])
raw = p.read_bytes()
res, err = save(p, 1, {"notes": "small fix"})
check("G5 a verified place with a problem: an edit is refused with its own message (not 'Can't verify yet')",
      "This place is verified, but it would have problems" in err and "Can't verify yet" not in err
      and p.read_bytes() == raw, err)
p = clip_file("PP-011", places=["not a place"])
res, err = save(p, 1, {"place_name": "x"})
check("F a place that is not {...}: refused", "There is no place 1" in err, err)

# H. a save works from a clip read without the transcript and leaves everything but the changed place alone
p = clip_file("PP-031")
whole = STORE.get("PP-031")
whole["stt"]["transcript"] = "the whole transcript"
whole["source"]["cover_url"] = "https://cloud/cover.jpg"
real_save(whole)
light = STORE.get_for_edit("PP-031")
same_version = tr.clip_version(whole) == tr.clip_version(light)
res, err = tr.save_review(STORE, light, 1, {"cleaner_note": "checked"}, AREAS), ""
after = STORE.get("PP-031")
check("H1 saving a clip read without the transcript keeps the transcript and the cover link",
      after["stt"]["transcript"] == "the whole transcript" and after["source"]["cover_url"] == "https://cloud/cover.jpg"
      and after["fields"][0]["cleaner_note"] == "checked" and after["fields"][1] == whole["fields"][1], after)
check("H2 the version is the same for the whole clip and the light read",
      same_version and tr.clip_version(after) == res["version"], res)
check("H3 only the changed place is sent: the other places and the clip are not written",
      "PP-031" not in SAVES, SAVES)
before = copy.deepcopy(STORE.snapshot())
res = tr.save_review(STORE, STORE.get_for_edit("PP-031"), 1, {"cleaner_note": "checked"}, AREAS)
check("H4 the same values again write nothing", not res["saved"] and STORE.snapshot() == before, res)

check("data/ not touched", {q: q.stat().st_mtime_ns for q in (PIPE / "data").rglob("*") if q.is_file()} == DATA_BEFORE)

print(f"\n{sum(results)}/{len(results)} passed")
sys.exit(0 if all(results) else 1)
