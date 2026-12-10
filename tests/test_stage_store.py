"""Offline checks for tvna/db/store.py: a clip dict goes to database rows and comes back the same.

No database connection: the row mapping is checked directly and the DbStore calls use a fake cursor.
"""
import contextlib
import copy
import json
import re
import sys
from datetime import date
from decimal import Decimal
from pathlib import Path

PIPE = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(PIPE))
import tvna.db.import_dev as d  # noqa: E402
import tvna.db.store as s  # noqa: E402

results = []


def check(name, cond, detail=""):
    results.append(cond)
    print(("PASS " if cond else "FAIL ") + name + ("" if cond else f"\n     {detail}"))


def template(name):
    return json.loads((PIPE / "templates" / name).read_text(encoding="utf-8"))


def plain(value):
    """What the database hands back: Jsonb -> dict, float -> Decimal for numeric, dates stay dates."""
    if hasattr(value, "obj"):
        return value.obj
    return value


def as_db_row(columns, values):
    row = {c: plain(v) for c, v in zip(columns, values)}
    if row.get("completeness") is not None:
        row["completeness"] = Decimal(str(row["completeness"]))
    return row


def round_trip(clip):
    row = as_db_row(s.CLIP_COLUMNS, d.clip_row(clip))
    fields = [as_db_row(s.FIELD_COLUMNS, f) for f in d.field_rows(clip)]
    return s.clip_from_rows(row, fields)


def full_clip():
    clip = template("tvna_clip_template.json")
    clip.update(clip_id="PP-aaa", audio_file="PP-aaa.wav", notes="n")
    clip["source"].update(url="https://www.tiktok.com/@a/video/1", video_id="1", platform="tiktok",
                          creator="@a", caption="hi", cover_url="https://cloud/x.jpg",
                          posted_at="2026-11-14", collected_at="2026-11-17")
    clip["stt"].update(tool="gemini", model="m", settings="s", transcript="hello")
    clip["extraction"] = {"method": "llm", "model": "m2", "prompt_version": "v5"}
    one = template("tvna_clip_place_template.json")
    one.update(place_id="tvna_p_bbb", place_name="Tea Kingdom", place_name_alt=["TK"], category=["cafe", "bar"],
               area="Chamkar Mon", speaker_opinion="nice", menu_items=["tea"], completeness=0.67,
               missing_fields=["area_description"], verification_status="verified", cleaned_by="Titi",
               confidence={"place_name": "high"}, missing_reasons={"price_range": "not mentioned"},
               evidence_text="Tea Kingdom", segment_ids=[1, 2], flags=["name_from_caption"])
    two = template("tvna_clip_place_template.json")
    two.update(place_name="Second", verification_status="needs_review")
    clip["fields"] = [one, two]
    return clip


# A. the column lists match the INSERT statements (a reordered column would silently misplace data)
def insert_columns(sql):
    return re.sub(r"\s+", "", re.search(r"INSERT INTO tvna\.\w+ \((.*?)\) VALUES", sql, re.S).group(1)).split(",")


check("A1 clip columns = CLIPS_SQL columns, same order", list(s.CLIP_COLUMNS) == insert_columns(d.CLIPS_SQL))
check("A2 field columns = FIELDS_SQL columns, same order", list(s.FIELD_COLUMNS) == insert_columns(d.FIELDS_SQL))

# B. a full clip comes back equal
clip = full_clip()
check("B1 full clip: rows -> dict gives back the same clip", round_trip(clip) == clip,
      json.dumps(round_trip(clip), indent=1, default=str))
dup = copy.deepcopy(clip)
dup["duplicate_of"] = "PP-zzz"
check("B2 duplicate_of is kept", round_trip(dup).get("duplicate_of") == "PP-zzz")
check("B3 no duplicate_of -> key absent, as in the files", "duplicate_of" not in round_trip(clip))
pending = copy.deepcopy(clip)
pending["source"]["cover_url"] = ""
no_cover = copy.deepcopy(clip)
no_cover["source"]["cover_url"] = None
check("B4 cover_url \"\" (not saved yet) and null (TikTok has no cover) stay different",
      round_trip(pending)["source"]["cover_url"] == "" and round_trip(no_cover)["source"]["cover_url"] is None,
      (round_trip(pending)["source"], round_trip(no_cover)["source"]))

# C. null vs [] for fields (stage 4's skip check relies on it)
fresh = template("tvna_clip_template.json")
fresh.update(clip_id="PP-new")
back = round_trip(fresh)
check("C1 fresh clip (stage 4 not run): extraction and fields are null",
      back["extraction"] is None and back["fields"] is None and back == fresh, back)
none_found = copy.deepcopy(clip)
none_found["fields"] = []
check("C2 stage 4 ran and found no places: fields is [], not null", round_trip(none_found)["fields"] == [],
      round_trip(none_found)["fields"])

# D. smaller details
sparse = copy.deepcopy(clip)
sparse["fields"][1]["menu_items"] = None
check("D1 menu_items null stays null", round_trip(sparse)["fields"][1]["menu_items"] is None)
check("D2 dates come back as YYYY-MM-DD text",
      round_trip(clip)["source"]["posted_at"] == "2026-11-14" and round_trip(clip)["source"]["collected_at"] == "2026-11-17")
check("D3 completeness comes back as a float", round_trip(clip)["fields"][0]["completeness"] == 0.67
      and isinstance(round_trip(clip)["fields"][0]["completeness"], float))
check("D4 field order is kept", [f["place_name"] for f in round_trip(clip)["fields"]] == ["Tea Kingdom", "Second"])
check("D5 date value is a real date in the row", d.clip_row(clip)[8] == date(2026, 11, 14))


# E. DbStore with a fake connection
class FakeCursor:
    def __init__(self, log, one=None):
        self.log, self.one = log, one

    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False

    def execute(self, sql, params=None):
        self.log.append(("execute", " ".join(sql.split()), params))

    def executemany(self, sql, rows):
        self.log.append(("executemany", " ".join(sql.split())[:30], list(rows)))

    def fetchone(self):
        return self.one

    def fetchall(self):
        return []


class FakeConn:
    def __init__(self, one=None):
        self.log, self.one = [], one

    def cursor(self, row_factory=None):
        return FakeCursor(self.log, self.one)

    @contextlib.contextmanager
    def pipeline(self):
        yield

    @contextlib.contextmanager
    def transaction(self):
        self.log.append(("begin",))
        yield
        self.log.append(("commit",))


conn = FakeConn()
s.DbStore(conn).save(clip)
kinds = [e[0] for e in conn.log]
check("E1 save: one transaction, clip upsert, fields insert, stale fields delete",
      kinds == ["begin", "execute", "executemany", "execute", "commit"], conn.log)
check("E2 save: 2 field rows written, rows from position 2 on are deleted",
      len(conn.log[2][2]) == 2 and conn.log[3][2] == ("PP-aaa", 2), conn.log[2:4])
conn = FakeConn()
s.DbStore(conn).save(fresh)
check("E3 save: a clip with no fields deletes every old field row and inserts none",
      [e[0] for e in conn.log] == ["begin", "execute", "execute", "commit"] and conn.log[2][2] == ("PP-new", 0), conn.log)
conn = FakeConn()
try:
    s.DbStore(conn).save(s.PartialClip(clip))
    refused = False
except ValueError:
    refused = True
check("E7 a clip read without some columns (PartialClip) is never saved: refused, nothing written",
      refused and [e[0] for e in conn.log] == ["begin"], conn.log)  # the transaction opens, nothing is written
conn = FakeConn()
s.DbStore(conn).all_small()
s.DbStore(conn).all_for_build()
sql = [e[1] for e in conn.log if e[0] == "execute"]
check("E8 the list read leaves out the transcript and the 4 big place columns; the build read keeps only what stage 6 joins",
      "stt_transcript" not in sql[0] and "ground_truth" not in sql[0] and "evidence_text" not in sql[0]
      and "source_creator" in sql[0] and "speaker_opinion" in sql[1] and "evidence_text" not in sql[1]
      and "source_caption" not in sql[1] and "stt_transcript" not in sql[1], sql)
conn = FakeConn()
s.DbStore(conn).save_fields("PP-aaa", {1: {"cleaner_note": " done ", "category": ["cafe"], "confidence": {"a": 1}}, 0: {}})
sql = [e for e in conn.log if e[0] == "execute"]
check("E9 save_fields: one transaction, one UPDATE per changed place, only those columns, only clip_fields",
      [e[0] for e in conn.log] == ["begin", "execute", "commit"] and len(sql) == 1
      and sql[0][1] == "UPDATE tvna.clip_fields SET category = %s::text[], cleaner_note = %s, confidence = %s::jsonb "
                       "WHERE clip_id = %s AND position = %s"
      and sql[0][2][1] == "done" and sql[0][2][0] == ["cafe"] and sql[0][2][3:] == ("PP-aaa", 1), conn.log)
conn = FakeConn()
try:
    s.DbStore(conn).save_fields("PP-aaa", {0: {"clip_id": "PP-other"}})
    refused = False
except ValueError:
    refused = True
check("E10 save_fields refuses a column that is not a place column (no SQL from a name)",
      refused and not [e for e in conn.log if e[0] == "execute"], conn.log)
conn = FakeConn()
s.DbStore(conn).get_for_edit("PP-aaa")
check("E11 the edit read takes the id, duplicate_of, extraction and the places, nothing else",
      all(c not in conn.log[0][1] for c in ("stt_transcript", "source_caption", "source_url", "ground_truth"))
      and "extraction_method" in conn.log[0][1] and "duplicate_of" in conn.log[0][1], conn.log)
conn = FakeConn()
s.DbStore(conn).get_for_view("PP-aaa")
s.DbStore(conn).all_for_edit()
view, every = conn.log[0][1], conn.log[1][1]
check("E12 the open-clip read leaves out only stt_settings, ground_truth and the cover link; all_for_edit is the edit read",
      all(c not in view for c in ("stt_settings", "ground_truth", "source_cover_url"))
      and all(c in view for c in ("stt_transcript", "source_caption", "source_url", "evidence_text"))
      and "stt_transcript" not in every and "source_caption" not in every and "WHERE clip_id = %s" not in every, conn.log)
check("E4 get: no such clip -> None", s.DbStore(FakeConn()).get("PP-none") is None)
check("E5 find_by_video: found -> its clip_id", s.DbStore(FakeConn(one=("PP-aaa",))).find_by_video("1") == "PP-aaa")
check("E6 find_by_video: not found -> None", s.DbStore(FakeConn(one=None)).find_by_video("2") is None)

print(f"\n{sum(results)}/{len(results)} passed")
sys.exit(0 if all(results) else 1)
