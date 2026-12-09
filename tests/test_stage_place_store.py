"""Offline checks for PlaceStore in tvna/db/store.py: a place dict goes to database rows and comes back the same.

No database connection: the row mapping is checked directly and the PlaceStore calls use a fake cursor.
"""
import contextlib
import copy
import json
import re
import sys
from pathlib import Path

PIPE = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(PIPE))
import tvna.db.import_dev as d  # noqa: E402
import tvna.db.store as s  # noqa: E402

results = []


def check(name, cond, detail=""):
    results.append(cond)
    print(("PASS " if cond else "FAIL ") + name + ("" if cond else f"\n     {detail}"))


def full_place():
    return {
        "place_id": "tvna_p_aaa",
        "place_name": "Beans Barley",
        "aliases": ["Beans Barley", "Beans Bali", "Beans and Barley"],
        "area": "Prampi Makara",
        "google_maps_url": "https://maps.app.goo.gl/x",
        "photos": [
            {"url": "https://c/1.jpg", "source": "Google Maps", "credit": "VS", "sha256": "ab12"},
            {"url": "https://c/2.jpg", "source": "Own photo", "credit": None, "sha256": "cd34"},
        ],
    }


def rows_of(place):
    """What the database would hand back for this place (dict rows, positions in order)."""
    row = dict(zip(s.PLACE_COLUMNS, d.place_row(place)))
    aliases = [{"place_id": r[0], "alias": r[1], "position": r[2]} for r in d.alias_rows(place)]
    photos = [dict(zip(s.PHOTO_COLUMNS, r)) for r in d.photo_rows(place)]
    return row, aliases, photos


def round_trip(place):
    return s.place_from_rows(*rows_of(place))


# A. the column lists match the INSERT statements (a reordered column would silently misplace data)
def insert_columns(sql):
    return re.sub(r"\s+", "", re.search(r"INSERT INTO tvna\.\w+ \((.*?)\)\s+VALUES", sql, re.S).group(1)).split(",")


check("A1 place columns = PLACES_SQL columns, same order", list(s.PLACE_COLUMNS) == insert_columns(d.PLACES_SQL))
check("A2 photo columns = PHOTOS_SQL columns, same order", list(s.PHOTO_COLUMNS) == insert_columns(d.PHOTOS_SQL))
template = json.loads((PIPE / "templates" / "tvna_places_template.json").read_text(encoding="utf-8"))
check("A3 the dict has the keys of the place template, same order",
      list(round_trip(full_place())) == list(template), list(round_trip(full_place())))

# B. a full place comes back equal
place = full_place()
check("B1 full place: rows -> dict gives back the same place", round_trip(place) == place,
      json.dumps(round_trip(place), indent=1))
check("B2 alias and photo order is kept",
      [a for a in round_trip(place)["aliases"]] == place["aliases"]
      and [p["url"] for p in round_trip(place)["photos"]] == ["https://c/1.jpg", "https://c/2.jpg"])

# C. each text value: filled, null, "", missing key
for key in ("place_name", "area", "google_maps_url"):
    filled = copy.deepcopy(place)
    nulled = copy.deepcopy(place)
    nulled[key] = None
    blank = copy.deepcopy(place)
    blank[key] = ""
    gone = copy.deepcopy(place)
    del gone[key]
    check(f"C {key}: filled stays, null / \"\" / missing come back null",
          round_trip(filled)[key] == place[key] and round_trip(nulled)[key] is None
          and round_trip(blank)[key] is None and round_trip(gone)[key] is None,
          [round_trip(x)[key] for x in (filled, nulled, blank, gone)])
for key in ("source", "credit", "sha256"):
    got = []
    for value in ("x", None, ""):
        p = copy.deepcopy(place)
        p["photos"][0][key] = value
        got.append(round_trip(p)["photos"][0][key])
    p = copy.deepcopy(place)
    del p["photos"][0][key]
    got.append(round_trip(p)["photos"][0][key])
    check(f"C photo {key}: filled stays, null / \"\" / missing come back null", got == ["x", None, None, None], got)

# D. smaller details
new = copy.deepcopy(template)
new["place_id"] = "tvna_p_new"
check("D1 new place (template): aliases [] and photos [], the rest null", round_trip(new) == new, round_trip(new))
no_lists = copy.deepcopy(new)
no_lists["aliases"] = None
no_lists["photos"] = None
del_lists = {k: v for k, v in new.items() if k not in ("aliases", "photos")}
check("D2 aliases / photos null or missing come back []",
      round_trip(no_lists) == new and round_trip(del_lists) == new)
messy = copy.deepcopy(place)
messy["aliases"] = ["A", "", "  ", None, "B", "A"]
check("D3 blank, null and repeated aliases are dropped, order kept", round_trip(messy)["aliases"] == ["A", "B"],
      round_trip(messy)["aliases"])
no_url = copy.deepcopy(place)
no_url["photos"].insert(0, {"url": "", "source": "x", "credit": None, "sha256": None})
no_url["photos"].insert(1, {"source": "y"})
check("D4 a photo with no url is dropped, the others keep their order",
      [p["url"] for p in round_trip(no_url)["photos"]] == ["https://c/1.jpg", "https://c/2.jpg"])


# E. PlaceStore with a fake connection
class FakeCursor:
    def __init__(self, conn):
        self.conn, self.last = conn, ""

    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False

    def execute(self, sql, params=None):
        self.last = " ".join(sql.split())
        self.conn.log.append(("execute", self.last, params))

    def executemany(self, sql, rows):
        self.conn.log.append(("executemany", " ".join(sql.split())[:32], list(rows)))

    def fetchall(self):
        if "FROM tvna.places p" not in self.last:
            return []
        rows = self.conn.tables["places"]
        if "WHERE place_id = %s" in self.last:
            rows = [r for r in rows if r["place_id"] == self.conn.log[-1][2][0]]
        child = lambda table, r: [c for c in self.conn.tables[table] if c["place_id"] == r["place_id"]]
        return [{**r, "alias_rows": child("place_aliases", r), "photo_rows": child("photos", r)} for r in rows]


class FakeConn:
    def __init__(self, *places):
        self.log, self.tables = [], {"places": [], "place_aliases": [], "photos": []}
        for p in places:
            row, aliases, photos = rows_of(p)
            self.tables["places"].append(row)
            self.tables["place_aliases"] += aliases
            self.tables["photos"] += photos

    def cursor(self, row_factory=None):
        return FakeCursor(self)

    @contextlib.contextmanager
    def pipeline(self):
        yield

    @contextlib.contextmanager
    def transaction(self):
        self.log.append(("begin",))
        yield
        self.log.append(("commit",))


conn = FakeConn()
s.PlaceStore(conn).save(place)
kinds = [e[0] for e in conn.log]
check("E1 save: one transaction, upsert, delete aliases, delete photos, insert aliases, insert photos",
      kinds == ["begin", "execute", "execute", "execute", "executemany", "executemany", "commit"], conn.log)
check("E2 save: 3 alias rows and 2 photo rows written", len(conn.log[4][2]) == 3 and len(conn.log[5][2]) == 2,
      conn.log[4:6])
conn = FakeConn()
s.PlaceStore(conn).save(new)
check("E3 save: a new place deletes old children and inserts none",
      [e[0] for e in conn.log] == ["begin", "execute", "execute", "execute", "commit"], conn.log)
check("E4 get: no such place -> None", s.PlaceStore(FakeConn()).get("tvna_p_none") is None)
check("E5 all: no places -> []", s.PlaceStore(FakeConn()).all() == [])
other = full_place()
other.update(place_id="tvna_p_bbb", place_name="Tea Kingdom", aliases=["TeaKingdom", "ទីឃីងដុំ"], photos=[])
store = s.PlaceStore(FakeConn(other, place))
check("E6 all: every place, ordered like the DB hands them back", [p["place_id"] for p in store.all()]
      == ["tvna_p_bbb", "tvna_p_aaa"], [p["place_id"] for p in store.all()])
check("E7 get: found -> the same dict", store.get("tvna_p_aaa") == place, store.get("tvna_p_aaa"))
check("E8 find_by_name: by place_name", store.find_by_name("Tea Kingdom") == ["tvna_p_bbb"])
check("E9 find_by_name: by alias (Khmer too)", store.find_by_name("ទីឃីងដុំ") == ["tvna_p_bbb"]
      and store.find_by_name("Beans Bali") == ["tvna_p_aaa"])
check("E10 find_by_name: case, spaces, punctuation and & ignored",
      store.find_by_name("  beans & barley! ") == ["tvna_p_aaa"] and store.find_by_name("TEA-KINGDOM") == ["tvna_p_bbb"])
check("E11 find_by_name: no match -> []", store.find_by_name("Nothing Like It") == [])
check("E12 find_by_name: empty or null name -> [] (never matches a place with a null name)",
      store.find_by_name("") == [] and store.find_by_name(None) == [] and store.find_by_name("  ") == [])
nameless = copy.deepcopy(new)
check("E13 find_by_name: a place with null name and no aliases is skipped, no crash",
      s.PlaceStore(FakeConn(nameless)).find_by_name("x") == [])

print(f"\n{sum(results)}/{len(results)} passed")
sys.exit(0 if all(results) else 1)
