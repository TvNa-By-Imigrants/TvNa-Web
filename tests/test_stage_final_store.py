"""Offline checks for FinalDatasetStore in db/store.py: a stage 6 record goes to table values, replace() adds,
updates and deletes in one transaction, get() reads one published row, and update_team_fields() saves the 8 team
fields guarded by published_at. No database connection: the SQL calls use a fake cursor.
"""
import contextlib
import copy
import datetime
import sys
from pathlib import Path

PIPE = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(PIPE))
sys.path.insert(0, str(PIPE / "db"))
import store as s  # noqa: E402

MISSING = object()
results = []


def check(name, cond, detail=""):
    results.append(cond)
    print(("PASS " if cond else "FAIL ") + name + ("" if cond else f"\n     {detail}"))


def record(**over):
    rec = {
        "place_id": "tvna_p_a", "place_name": "Tea Kingdom", "category": ["cafe"], "price_range": ["$1-3"],
        "area": "Chamkar Mon", "area_description": ["near the market"], "google_maps_url": "https://maps.app.goo.gl/x",
        "photos": [{"url": "https://c/1.jpg", "source": "Google Maps", "credit": "Dara"}],
        "opening_hours": ["7am-10pm"], "menu_items": ["tea"], "popularity": 2,
        "mentions": [{"clip_id": "PP-1", "creator": "@a", "video_url": "https://t/1", "cover_url": "https://c/c1.jpg",
                      "speaker_opinion": "Good tea"}],
    } | over
    return {k: v for k, v in rec.items() if v is not MISSING}


def stored(rec):
    """What the database hands back for this record: the same values, as lists and dicts."""
    return copy.deepcopy(s.final_row(rec))


# A. final_row: every column, filled / null / "" / missing
row = s.final_row(record())
check("A1 filled record: 12 values in column order, mention cut to clip_id + speaker_opinion",
      len(row) == len(s.FINAL_COLUMNS) == 12 and row[0] == "tvna_p_a" and row[4] == 2 and row[5] == ["cafe"]
      and row[11] == [{"clip_id": "PP-1", "speaker_opinion": "Good tea"}]
      and row[10] == [{"url": "https://c/1.jpg", "source": "Google Maps", "credit": "Dara"}], row)
for key, index in (("place_name", 1), ("area", 2), ("google_maps_url", 3)):
    for label, value in (("null", None), ('""', ""), ("spaces", "  "), ("missing", MISSING)):
        check(f"A2 {key} {label} -> null", s.final_row(record(**{key: value}))[index] is None)
for key, index in (("category", 5), ("price_range", 6), ("area_description", 7), ("opening_hours", 8),
                   ("menu_items", 9), ("photos", 10), ("mentions", 11)):
    for label, value in (("null", None), ("[]", []), ("missing", MISSING)):
        check(f"A3 {key} {label} -> []", s.final_row(record(**{key: value}))[index] == [])
for label, value in (("null", None), ("missing", MISSING), ("0", 0)):
    check(f"A4 popularity {label} -> 0", s.final_row(record(popularity=value))[4] == 0)
check("A5 a mention with opinion null / '' / missing -> null",
      [s.final_row(record(mentions=[{"clip_id": "PP-1", "speaker_opinion": v}]))[11][0]["speaker_opinion"]
       for v in (None, "")]
      + [s.final_row(record(mentions=[{"clip_id": "PP-1"}]))[11][0]["speaker_opinion"]] == [None, None, None])
check("A6 same record twice -> same values", s.final_row(record()) == s.final_row(record()))

# B. plan_changes: a new place is built from the clips; an existing row keeps its 8 team fields (place_name, area,
#    google_maps_url and the five lists) and only refreshes popularity / photos / mentions.
a, b = record(), record(place_id="tvna_p_b", place_name="Brown Coffee")
existing = {"tvna_p_a": stored(a), "tvna_p_b": stored(b)}
check("B1 identical build: nothing written, nothing deleted, 2 unchanged",
      s.plan_changes(existing, [a, b]) == ([], [], 2))
check("B2 empty table + records: both built from the clips",
      s.plan_changes({}, [a, b])[0] == [s.final_row(a), s.final_row(b)])

# B3 a team field changed in the clips is kept: the row is not written (filled value, null, "" and missing all kept)
for label, change in (("place_name", {"place_name": "Tea House"}), ("place_name null", {"place_name": None}),
                      ('place_name ""', {"place_name": ""}), ("place_name missing", {"place_name": MISSING}),
                      ("area", {"area": "Toul Kork"}), ("area null", {"area": None}), ('area ""', {"area": ""}),
                      ("google_maps_url", {"google_maps_url": "https://maps.app.goo.gl/z"}),
                      ("google_maps_url null", {"google_maps_url": None}),
                      ("category", {"category": ["cafe", "bar"]}), ("category []", {"category": []}),
                      ("category null", {"category": None}), ("category missing", {"category": MISSING}),
                      ("price_range", {"price_range": ["$5"]}), ("area_description", {"area_description": ["x"]}),
                      ("opening_hours", {"opening_hours": ["9am-5pm"]}), ("menu_items", {"menu_items": ["coffee"]})):
    got = s.plan_changes(existing, [record(**change), b])
    check(f"B3 team field {label} changed: row kept, not written", got == ([], [], 2), got)

# B4 a refresh field changed in the clips is written; the written row keeps the stored team fields and takes the fresh
#    popularity / photos / mentions (merge checked exactly, so a keep-the-whole-stored or take-the-whole-fresh bug fails)
for label, change in (("popularity", {"popularity": 3}),
                      ("photo credit", {"photos": [{"url": "https://c/1.jpg", "source": "Google Maps", "credit": "X"}]}),
                      ("photos []", {"photos": []}),
                      ("mention opinion", {"mentions": [{"clip_id": "PP-1", "speaker_opinion": "New"}]}),
                      ("extra mention", {"mentions": a["mentions"] + [{"clip_id": "PP-2", "speaker_opinion": None}]})):
    expected = list(stored(a))
    fresh = s.final_row(record(**change))
    for i in s.FINAL_REFRESH_INDEX:
        expected[i] = fresh[i]
    got = s.plan_changes(existing, [record(**change), b])
    check(f"B4 refresh field {label} changed: only that place written, team kept, refresh updated",
          got == ([tuple(expected)], [], 1), got)
w = s.plan_changes(existing, [record(place_name="Tea House", popularity=9), b])[0]
check("B5 team + refresh both change: row written, place_name kept, popularity refreshed",
      [r[0] for r in w] == ["tvna_p_a"] and w[0][1] == "Tea Kingdom" and w[0][4] == 9, w)
check("B6 a change only in creator / video_url / cover_url (kept in tvna.clips) writes nothing",
      s.plan_changes(existing, [record(mentions=[{"clip_id": "PP-1", "creator": "@z", "video_url": None,
                                                  "cover_url": None, "speaker_opinion": "Good tea"}]), b])
      == ([], [], 2))
check('B7 "" equals null in a refreshed photo credit: unchanged',
      s.plan_changes(
          {"tvna_p_a": stored(record(photos=[{"url": "https://c/1.jpg", "source": "Google Maps", "credit": None}]))},
          [record(photos=[{"url": "https://c/1.jpg", "source": "Google Maps", "credit": ""}])]) == ([], [], 1))
check("B8 a place no longer built is deleted", s.plan_changes(existing, [a]) == ([], ["tvna_p_b"], 1))
check("B9 empty build deletes every row", s.plan_changes(existing, []) == ([], ["tvna_p_a", "tvna_p_b"], 0))
check("B10 empty table + empty build: nothing", s.plan_changes({}, []) == ([], [], 0))


# C. FinalDatasetStore.replace with a fake connection
class FakeCursor:
    def __init__(self, conn):
        self.conn = conn

    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False

    def execute(self, sql, params=None):
        self.conn.log.append(("execute", " ".join(sql.split()), params))

    def fetchall(self):
        return [tuple(r) for r in self.conn.table]


class FakeConn:
    def __init__(self, *records):
        self.log, self.table = [], [stored(r) for r in records]

    def cursor(self):
        return FakeCursor(self)

    @contextlib.contextmanager
    def transaction(self):
        self.log.append(("begin",))
        yield
        self.log.append(("commit",))


def kinds(conn):
    return [e[0] if e[0] != "execute" else e[1].split()[0] for e in conn.log]


conn = FakeConn(a, b)
counts = s.FinalDatasetStore(conn).replace([record(popularity=5), record(place_id="tvna_p_c")])
check("C1 one transaction: read, upsert the refreshed + the new place, delete the missing one",
      kinds(conn) == ["begin", "SELECT", "INSERT", "INSERT", "DELETE", "commit"], conn.log)
check("C2 counts", counts == {"added": 1, "changed": 1, "removed": 1, "unchanged": 0}, counts)
check("C3 delete names only the missing place", conn.log[4][2] == (["tvna_p_b"],), conn.log[4])
check("C4 upsert sets published_at = now() and only for written rows",
      all("published_at = now()" in e[1] for e in conn.log if e[0] == "execute" and e[1].startswith("INSERT"))
      and [e[2][0] for e in conn.log if e[0] == "execute" and e[1].startswith("INSERT")] == ["tvna_p_a", "tvna_p_c"])
a_insert = next(e for e in conn.log if e[0] == "execute" and e[1].startswith("INSERT") and e[2][0] == "tvna_p_a")
check("C4b the refreshed row keeps place_name and takes the new popularity",
      a_insert[2][1] == "Tea Kingdom" and a_insert[2][4] == 5, a_insert)
conn = FakeConn(a, b)
counts = s.FinalDatasetStore(conn).replace([a, b])
check("C5 nothing changed: only the read, no INSERT, no DELETE, nothing counted",
      kinds(conn) == ["begin", "SELECT", "commit"] and counts == {"added": 0, "changed": 0, "removed": 0, "unchanged": 2},
      (conn.log, counts))
conn = FakeConn(a, b)
counts = s.FinalDatasetStore(conn).replace([])
check("C6 empty build: deletes both, writes nothing",
      kinds(conn) == ["begin", "SELECT", "DELETE", "commit"] and conn.log[2][2] == (["tvna_p_a", "tvna_p_b"],)
      and counts["removed"] == 2, conn.log)
conn = FakeConn()
counts = s.FinalDatasetStore(conn).replace([])
check("C7 empty table, empty build: only the read", kinds(conn) == ["begin", "SELECT", "commit"], conn.log)

# D. FinalDatasetStore.get and update_team_fields with a fake row-returning connection.
T0 = datetime.datetime(2026, 12, 6, 10, 0, 0)
T1 = datetime.datetime(2026, 12, 6, 11, 0, 0)  # what the fake "now()" sets on an update


def db_row(rec, published_at=T0):
    """What the database stores for a record (dict_row shape): FINAL_COLUMNS values + published_at."""
    row = dict(zip(s.FINAL_COLUMNS, copy.deepcopy(s.final_row(rec))))
    row["published_at"] = published_at
    return row


class FinalCursor:
    def __init__(self, conn):
        self.conn, self._one = conn, None

    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False

    def execute(self, sql, params=None):
        sql = " ".join(sql.split())
        self.conn.log.append(sql.split()[0] if not sql.startswith("SELECT published_at") else "SELECT-guard")
        if sql.startswith("SELECT published_at"):
            row = self.conn.table.get(params[0])
            self._one = {"published_at": row["published_at"]} if row else None
        elif sql.startswith("SELECT"):
            row = self.conn.table.get(params[-1])
            self._one = dict(row) if row else None
        elif sql.startswith("UPDATE"):
            *vals, place_id = params
            row = dict(self.conn.table[place_id])
            for col, value in zip(s.FINAL_TEAM_COLUMNS, vals):
                row[col] = value
            row["published_at"] = self.conn.now
            self.conn.table[place_id] = row
            self._one = dict(row)

    def fetchone(self):
        return self._one


class FinalConn:
    def __init__(self, table, now=T1):
        self.table, self.log, self.now = table, [], now

    def cursor(self, row_factory=None):
        return FinalCursor(self)

    @contextlib.contextmanager
    def transaction(self):
        self.log.append("begin")
        yield
        self.log.append("commit")


got = s.FinalDatasetStore(FinalConn({"tvna_p_a": db_row(record())})).get("tvna_p_a")
check("D1 get returns the 8 team fields, popularity/photos/mentions and published_at (ISO)",
      got["place_name"] == "Tea Kingdom" and got["area"] == "Chamkar Mon" and got["category"] == ["cafe"]
      and got["menu_items"] == ["tea"] and got["popularity"] == 2 and len(got["photos"]) == 1
      and len(got["mentions"]) == 1 and got["published_at"] == T0.isoformat(), got)
check("D2 get on a place with no row -> None",
      s.FinalDatasetStore(FinalConn({"tvna_p_a": db_row(record())})).get("tvna_p_x") is None)
check("D3 get: a null list comes back as []",
      s.FinalDatasetStore(FinalConn({"tvna_p_a": db_row(record(menu_items=None))})).get("tvna_p_a")["menu_items"] == [])

# E. update_team_fields: guarded by published_at, writes only the 8 team columns, "" / missing normalised.
table = {"tvna_p_a": db_row(record())}
conn = FinalConn(table)
status, row = s.FinalDatasetStore(conn).update_team_fields(
    "tvna_p_a", {"place_name": "Tea House", "area": "Toul Kork", "google_maps_url": "https://maps.app.goo.gl/z",
                 "category": ["cafe", "bar"], "price_range": ["$5"], "area_description": ["x"],
                 "opening_hours": ["9am-5pm"], "menu_items": ["coffee", "tea"]}, T0.isoformat())
check("E1 ok: returns the saved row with the new team values and the bumped published_at",
      status == "ok" and row["place_name"] == "Tea House" and row["category"] == ["cafe", "bar"]
      and row["menu_items"] == ["coffee", "tea"] and row["published_at"] == T1.isoformat(), (status, row))
check("E1b ok keeps popularity/photos/mentions untouched",
      row["popularity"] == 2 and len(row["photos"]) == 1 and len(row["mentions"]) == 1, row)
check("E1c one guarded transaction: begin, SELECT-guard, UPDATE, commit; no other table read",
      conn.log == ["begin", "SELECT-guard", "UPDATE", "commit"], conn.log)
check("E1d the table now holds the new values", table["tvna_p_a"]["place_name"] == "Tea House")

# E2 stale: published_at does not match -> no write, current published_at returned
table = {"tvna_p_a": db_row(record())}
conn = FinalConn(table)
status, now_at = s.FinalDatasetStore(conn).update_team_fields("tvna_p_a", {"place_name": "Tea House"}, "2000-01-01T00:00:00")
check("E2 stale: ('stale', current published_at), nothing written",
      status == "stale" and now_at == T0.isoformat() and "UPDATE" not in conn.log
      and table["tvna_p_a"]["place_name"] == "Tea Kingdom", (status, now_at, conn.log))

# E3 missing row
conn = FinalConn({"tvna_p_a": db_row(record())})
check("E3 no such row -> ('missing', None), no UPDATE",
      s.FinalDatasetStore(conn).update_team_fields("tvna_p_x", {"place_name": "X"}, T0.isoformat()) == ("missing", None)
      and "UPDATE" not in conn.log)

# E4 a team field filled / null / "" / missing: text -> null for "", list -> [] when missing
for label, fields, col, want in (
        ("place_name filled", {"place_name": "New"}, "place_name", "New"),
        ("place_name null", {"place_name": None}, "place_name", None),
        ('place_name ""', {"place_name": ""}, "place_name", None),
        ("place_name spaces", {"place_name": "  "}, "place_name", None),
        ("place_name missing", {}, "place_name", None),
        ("google_maps_url missing", {}, "google_maps_url", None),
        ("category filled", {"category": ["bar"]}, "category", ["bar"]),
        ("category null", {"category": None}, "category", []),
        ("category []", {"category": []}, "category", []),
        ("category missing", {}, "category", [])):
    conn = FinalConn({"tvna_p_a": db_row(record())})
    status, row = s.FinalDatasetStore(conn).update_team_fields("tvna_p_a", fields, T0.isoformat())
    check(f"E4 {label} -> {want!r}", status == "ok" and row[col] == want, (label, row.get(col)))

# F. published_mentions: (place_id, clip_id) for every mention; null / [] / malformed mentions give nothing and no crash.
class MentionsCursor:
    def __init__(self, rows):
        self.rows = rows

    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False

    def execute(self, sql, params=None):
        self.sql = " ".join(sql.split())

    def fetchall(self):
        return self.rows


class MentionsConn:
    def __init__(self, rows):
        self.rows = rows

    def cursor(self, row_factory=None):
        return MentionsCursor(self.rows)


pairs = s.FinalDatasetStore(MentionsConn([
    ("tvna_p_a", [{"clip_id": "PP-1", "speaker_opinion": None}, {"clip_id": "PP-2"}]), ("tvna_p_b", None),
    ("tvna_p_c", []), ("tvna_p_d", [{}, {"clip_id": None}, {"clip_id": 5}, "x"])])).published_mentions()
check("F1 one pair per mention with a text clip_id; null, [] and malformed mentions give none",
      pairs == {("tvna_p_a", "PP-1"), ("tvna_p_a", "PP-2")}, pairs)

print(f"\n{sum(results)}/{len(results)} passed")
sys.exit(0 if all(results) else 1)
