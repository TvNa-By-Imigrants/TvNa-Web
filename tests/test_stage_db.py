"""Offline checks for db/import_dev.py (B2): JSON -> row mapping, validation, duplicate handling.

No database connection here: the live import is run by hand. These check the pure parts and the
dry-run wiring, so a mistake is caught before the files touch Postgres.
"""
import contextlib
import io
import json
import shutil
import sys
import tempfile
from datetime import date
from pathlib import Path

PIPE = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(PIPE))
sys.path.insert(0, str(PIPE / "db"))
import import_dev as d  # noqa: E402

WORK = Path(tempfile.mkdtemp(prefix="tvna-test-db-"))
results = []


def check(name, cond, detail=""):
    results.append(cond)
    print(("PASS " if cond else "FAIL ") + name + ("" if cond else f"\n     {detail}"))


def write(path, data):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")


# A. one full clip field: every column is mapped, and lists drop null/non-text entries
FIELD = {
    "place_id": "tvna_p_x", "place_name": "Tea Kingdom",
    "place_name_alt": ["Tea Kingdom Khmer", None, ""],
    "category": ["cafe", "", "bar", "cafe"], "price_range": "$5-10",
    "area": "Chamkar Mon", "area_description": "near Russian Market",
    "google_maps_url": "https://maps.app.goo.gl/x", "opening_hours": "7am-10pm",
    "speaker_opinion": "Good tea", "menu_items": ["Jasmine tea", 5, None],
    "completeness": 0.67, "missing_fields": ["area", None],
    "verification_status": "verified", "cleaned_by": "Titi", "cleaner_note": None,
    "notes": None, "confidence": {"place_name": "high"}, "missing_reasons": {},
    "evidence_text": "Tea Kingdom", "segment_ids": [1, 2, "3", True],
    "flags": ["name_from_caption"],
}
row = d.field_rows({"clip_id": "PP-1", "fields": [FIELD]})[0]
check("A1 field: clip_id and position", row[0] == "PP-1" and row[1] == 0, row[:2])
check("A2 field: place_id and name", row[2] == "tvna_p_x" and row[3] == "Tea Kingdom", row[2:4])
check("A3 field: place_name_alt drops null and empty", row[4] == ["Tea Kingdom Khmer"], row[4])
check("A3b field: category is a list (blank dropped)", row[5] == ["cafe", "bar", "cafe"], row[5])
check("A4 field: scalars", row[6:13] == ("$5-10", "Chamkar Mon", "near Russian Market",
                                          "https://maps.app.goo.gl/x", "7am-10pm", "Good tea", ["Jasmine tea"]),
      row[6:13])
check("A5 field: completeness", row[13] == 0.67, row[13])
check("A6 field: missing_fields drops null", row[14] == ["area"], row[14])
check("A7 field: review scalars", row[15:19] == ("verified", "Titi", None, None), row[15:19])
check("A8 field: confidence is jsonb", row[19].obj == {"place_name": "high"}, row[19])
check("A9 field: missing_reasons is jsonb", row[20].obj == {}, row[20])
check("A10 field: evidence_text", row[21] == "Tea Kingdom", row[21])
check("A11 field: segment_ids keeps ints only", row[22] == [1, 2], row[22])
check("A12 field: flags", row[23] == ["name_from_caption"], row[23])
check("A13 field: old single-text category is a one-item list; null, \"\", [] and missing -> []",
      [d.field_rows({"clip_id": "PP-1", "fields": [f]})[0][5]
       for f in ({"category": "cafe"}, {"category": None}, {"category": ""}, {"category": []}, {})]
      == [["cafe"], [], [], [], []])

# B. an empty field object: no crash, empty lists, null scalars, empty jsonb
empty = d.field_rows({"clip_id": "PP-2", "fields": [{}]})[0]
check("B1 empty field: arrays are []", empty[4] == [] and empty[5] == [] and empty[12] == [] and empty[14] == []
      and empty[22] == [] and empty[23] == [], empty)
check("B2 empty field: scalars are null", empty[2] is None and empty[13] is None and empty[15] is None, empty)
check("B3 empty field: jsonb is {}", empty[19].obj == {} and empty[20].obj == {}, (empty[19], empty[20]))

# C. fields null / wrong shape
check("C1 fields null -> no rows", d.field_rows({"clip_id": "PP-3", "fields": None}) == [])
check("C2 fields missing -> no rows", d.field_rows({"clip_id": "PP-3"}) == [])
try:
    d.field_rows({"clip_id": "PP-3", "fields": "nope"})
    check("C3 fields not a list -> clear error", False)
except d.ImportProblem as e:
    check("C3 fields not a list -> clear error", "must be a list or null" in str(e), e)
try:
    d.field_rows({"clip_id": "PP-3", "fields": ["nope"]})
    check("C4 field not an object -> clear error", False)
except d.ImportProblem as e:
    check("C4 field not an object -> clear error", "must be an object" in str(e), e)

# D. clip row: source/stt/extraction flattened, dates parsed, missing parts -> null
clip = {
    "clip_id": "PP-4", "audio_file": "PP-004.wav",
    "source": {"url": "https://tiktok/x", "video_id": "1", "platform": "tiktok",
               "creator": "@a", "caption": "hi", "cover_url": "https://cloud/x",
               "posted_at": "2026-11-14", "collected_at": "2026-11-17"},
    "stt": {"tool": "gemini", "model": "m", "settings": "s", "transcript": "t"},
    "ground_truth": None,
    "extraction": {"method": "llm", "model": "m2", "prompt_version": "v5"},
    "notes": "n",
}
crow = d.clip_row(clip)
check("D1 clip: id and audio", crow[0] == "PP-4" and crow[1] == "PP-004.wav", crow[:2])
check("D2 clip: source", crow[2:8] == ("https://tiktok/x", "1", "tiktok", "@a", "hi", "https://cloud/x"), crow[2:8])
check("D3 clip: dates", crow[8] == date(2026, 11, 14) and crow[9] == date(2026, 11, 17), crow[8:10])
check("D4 clip: stt", crow[10:14] == ("gemini", "m", "s", "t"), crow[10:14])
check("D5 clip: extraction", crow[15:18] == ("llm", "m2", "v5"), crow[15:18])
check("D6 clip: duplicate_of and notes", crow[18] is None and crow[19] == "n", crow[18:20])
bare = d.clip_row({"clip_id": "PP-5"})
check("D7 clip with no source/stt/extraction: all null", all(v is None for v in bare[1:]), bare)

# E. photos: skip an entry without a URL, keep file order with contiguous positions
photos = d.photo_rows({"place_id": "p", "photos": [
    {"url": "u1", "source": "Google Maps", "credit": "VS", "sha256": "h1"},
    {"url": ""}, {"source": "no url"}, {"url": "u2"},
]})
check("E1 photos: skipped entries, contiguous positions",
      photos == [("p", 0, "u1", "Google Maps", "VS", "h1"), ("p", 1, "u2", None, None, None)], photos)
check("E2 photos: null/missing -> []", d.photo_rows({"place_id": "p", "photos": None}) == []
      and d.photo_rows({"place_id": "p"}) == [])

# F. aliases: drop empty, remove repeats, keep order
aliases = d.alias_rows({"place_id": "p", "aliases": ["Beans Barley", "", None, "Beans Bali", "Beans Barley"]})
check("F1 aliases: dedupe, drop empty, keep order",
      aliases == [("p", "Beans Barley", 0), ("p", "Beans Bali", 1)], aliases)

# G. duplicate clip files: a colliding clip_id is skipped; a unique one is imported with duplicate_of
CLIPS = WORK / "clips"
write(CLIPS / "A.json", {"clip_id": "PP-1", "fields": None})
write(CLIPS / "duplicates" / "A.json", {"clip_id": "PP-1", "duplicate_of": "PP-1", "fields": None})
write(CLIPS / "duplicates" / "B.json", {"clip_id": "PP-2", "duplicate_of": "PP-1", "fields": None})
clips, skipped = d.read_clips(CLIPS)
check("G1 duplicate handling: active + unique duplicate, colliding one skipped",
      [c["clip_id"] for _, c in clips] == ["PP-1", "PP-2"] and len(skipped) == 1, (clips, skipped))
check("G2 duplicate handling: duplicate_of kept", d.clip_row(clips[1][1])[18] == "PP-1")
check("G3 duplicate handling: skipped file is named", skipped[0][0].name == "A.json", skipped)

# H. validation: unknown place_id, unknown district, unknown duplicate_of
AREAS = [{"district": "Chamkar Mon", "district_km": "ចំការមន"}]
PLACES = [(Path("place.json"), {"place_id": "tvna_p_1", "place_name": "A", "area": "Chamkar Mon",
                                "photos": []})]
good = [(Path("clip.json"), {"clip_id": "PP-1", "duplicate_of": None,
                             "fields": [{"place_id": "tvna_p_1", "area": "Chamkar Mon"}]})]
try:
    d.validate(PLACES, good, AREAS)
    check("H1 validation: good links pass", True)
except d.ImportProblem as e:
    check("H1 validation: good links pass", False, e)
bad_place = [(Path("clip.json"), {"clip_id": "PP-1", "duplicate_of": None,
                                  "fields": [{"place_id": "tvna_p_missing", "area": None}]})]
try:
    d.validate(PLACES, bad_place, AREAS)
    check("H2 validation: unknown place_id refused", False)
except d.ImportProblem as e:
    check("H2 validation: unknown place_id refused", "has no file in the places folder" in str(e), e)
bad_area = [(Path("place.json"), {"place_id": "tvna_p_1", "place_name": "A", "area": "7 Makara",
                                  "photos": []})]
try:
    d.validate(bad_area, good, AREAS)
    check("H3 validation: unknown district refused", False)
except d.ImportProblem as e:
    check("H3 validation: unknown district refused", "is not a district" in str(e), e)
bad_dup = [(Path("clip.json"), {"clip_id": "PP-1", "duplicate_of": "PP-missing", "fields": None})]
try:
    d.validate(PLACES, bad_dup, AREAS)
    check("H4 validation: unknown duplicate_of refused", False)
except d.ImportProblem as e:
    check("H4 validation: unknown duplicate_of refused", "has no clip file" in str(e), e)
bad_photos = [(Path("place.json"), {"place_id": "tvna_p_1", "place_name": "A", "area": None,
                                    "photos": "not a list"})]
try:
    d.validate(bad_photos, [], AREAS)
    check("H5 validation: photos not a list refused", False)
except d.ImportProblem as e:
    check("H5 validation: photos not a list refused", "must be a list or null" in str(e), e)
try:
    d.validate([], [], {"district": "Chamkar Mon"})
    check("H6 validation: areas not a list refused", False)
except d.ImportProblem as e:
    check("H6 validation: areas not a list refused", "must be a list" in str(e), e)

# I. dates and numbers: null/empty -> None, a hand-typed value -> None, a bad date is named
check("I1 date: null/empty -> None", d.date_or_none(None) is None and d.date_or_none("") is None)
check("I2 date: ISO -> date", d.date_or_none("2026-12-03") == date(2026, 12, 3))
try:
    d.date_or_none("3/12/2026")
    check("I3 date: bad shape -> ValueError", False)
except ValueError:
    check("I3 date: bad shape -> ValueError", True)
check("I4 number: null/non-number -> None", d.number_or_none(None) is None
      and d.number_or_none("0.5") is None and d.number_or_none(True) is None)
check("I5 number: int/float -> float", d.number_or_none(1) == 1.0 and d.number_or_none(0.67) == 0.67)

# J. first migration: rerunnable, and every planned table is there
schema = (PIPE / "db" / "migrations" / "001_initial.sql").read_text(encoding="utf-8")
tables = ["areas", "places", "place_aliases", "photos", "clips", "clip_fields"]
check("J1 schema: creates the tvna schema if missing", "CREATE SCHEMA IF NOT EXISTS tvna" in schema)
check("J2 schema: all six tables, rerunnable",
      all(f"CREATE TABLE IF NOT EXISTS tvna.{t}" in schema for t in tables), tables)
check("J3 schema: no CREATE TABLE without IF NOT EXISTS",
      all("IF NOT EXISTS" in line for line in schema.splitlines() if line.startswith("CREATE TABLE")),
      [line for line in schema.splitlines() if line.startswith("CREATE TABLE")])

# L. migrations: numbered files run in order, once each; an applied one never runs again
mig = WORK / "migrations"
mig.mkdir()
for name in ("002_add_x.sql", "001_initial.sql", "notes.txt"):
    (mig / name).write_text("select 1;", encoding="utf-8")
files = d.migration_files(mig)
check("L1 migrations: only .sql files, in version order",
      [f.name for f in files] == ["001_initial.sql", "002_add_x.sql"], files)
check("L2 migrations: nothing applied -> all pending",
      [f.stem for f in d.pending_migrations(files, set())] == ["001_initial", "002_add_x"])
check("L3 migrations: applied ones are skipped",
      [f.stem for f in d.pending_migrations(files, {"001_initial"})] == ["002_add_x"])
check("L4 migrations: all applied -> none pending", d.pending_migrations(files, {"001_initial", "002_add_x"}) == [])


class FakeCursor:
    def __init__(self, applied):
        self.applied, self.ran = applied, []

    def execute(self, sql, params=None):
        self.ran.append((sql, params))

    def fetchall(self):
        return [(v,) for v in self.applied]


cur = FakeCursor({"001_initial"})
done = d.apply_migrations(cur, mig)
inserted = [p for s, p in cur.ran if s.startswith("INSERT INTO tvna.schema_migrations")]
check("L5 apply: runs only the new file and records only it", done == ["002_add_x"] and inserted == [("002_add_x",)],
      (done, inserted))
cur = FakeCursor({"001_initial", "002_add_x"})
check("L6 apply: up to date -> nothing run, nothing recorded",
      d.apply_migrations(cur, mig) == [] and not any(s.startswith("INSERT") for s, _ in cur.ran))

# K. dry run: reads the real files, validates, and never connects
sys.argv = ["import_dev.py", "--dry-run"]
out = io.StringIO()
with contextlib.redirect_stdout(out):
    d.main()
text = out.getvalue()
check("K1 dry run: prints the plan and says nothing changed",
      "Would import:" in text and "Dry run: no connection, nothing changed." in text, text)

print(f"\n{sum(results)}/{len(results)} passed")
shutil.rmtree(WORK, ignore_errors=True)
sys.exit(0 if all(results) else 1)
