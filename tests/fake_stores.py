"""In-memory stand-ins for DbStore and PlaceStore (same calls, deep copies like a database), for the offline app tests."""
import contextlib
import copy
import json

from tvna.db.store import FINAL_COLUMNS, FINAL_LIST_COLUMNS, FINAL_TEAM_SCALARS, PartialClip, plan_changes
from tvna.common import name_key, text_or_none


class FakeClipStore:
    def __init__(self):
        self.clips = {}

    def get(self, clip_id):
        return copy.deepcopy(self.clips.get(clip_id))

    def all(self):
        return [copy.deepcopy(self.clips[k]) for k in sorted(self.clips)]

    def all_small(self):
        return self.all()

    def all_for_build(self):
        return self.all()

    def get_for_build(self, clip_id):
        return self.get(clip_id)

    def get_for_view(self, clip_id):
        """Like the real read: everything except stt settings, ground_truth and the cover link (null)."""
        clip = self.get(clip_id)
        if clip is None:
            return None
        clip["ground_truth"] = None
        if isinstance(clip.get("stt"), dict):
            clip["stt"]["settings"] = None
        if isinstance(clip.get("source"), dict):
            clip["source"]["cover_url"] = None
        return PartialClip(clip)

    def all_for_edit(self):
        return [self.get_for_edit(k) for k in sorted(self.clips)]

    def get_for_edit(self, clip_id):
        """Only what the real read gives: the id, duplicate_of, extraction and fields; everything else is null."""
        clip = self.get(clip_id)
        if clip is None:
            return None
        keep = ("clip_id", "duplicate_of", "extraction", "fields")
        return PartialClip({k: (v if k in keep else None) for k, v in clip.items()})

    def save_fields(self, clip_id, changes):
        for position, values in changes.items():
            self.clips[clip_id]["fields"][position].update(copy.deepcopy(values))

    def save(self, clip):
        self.clips[clip["clip_id"]] = copy.deepcopy(clip)

    def snapshot(self):
        return copy.deepcopy(self.clips)


class FakePlaceStore:
    def __init__(self):
        self.places = {}

    def get(self, place_id):
        return copy.deepcopy(self.places.get(place_id))

    def all(self):
        return [copy.deepcopy(self.places[k]) for k in sorted(self.places)]

    def find_by_name(self, name):
        key = name_key(name)
        return [p["place_id"] for p in self.all() if key and key in {name_key(n) for n in [p["place_name"], *p["aliases"]]}]

    def save(self, place):
        self.places[place["place_id"]] = copy.deepcopy(place)

    def snapshot(self):
        return copy.deepcopy(self.places)


class FakeFinalStore:
    """In-memory stand-in for FinalDatasetStore: same replace(), same plan_changes. published_at is a counter
    (the number of the run that wrote the row), so a test sees whether a re-run moved it."""
    def __init__(self):
        self.rows, self.published_at, self.runs, self.error = {}, {}, 0, None

    def replace(self, records, prune=True):
        if self.error:
            raise self.error
        self.runs += 1
        to_write, to_delete, unchanged = plan_changes(self.rows, records)
        if not prune:
            to_delete = []
        added = sum(1 for row in to_write if row[0] not in self.rows)
        for row in to_write:
            self.rows[row[0]] = copy.deepcopy(row)
            self.published_at[row[0]] = self.runs
        for place_id in to_delete:
            del self.rows[place_id], self.published_at[place_id]
        return {"added": added, "changed": len(to_write) - added, "removed": len(to_delete), "unchanged": unchanged}

    def get(self, place_id):
        """The published row as final_display() gives it; published_at is the run counter as a string, so the
        version guard (update_team_fields) can be exercised offline. None when there is no such row."""
        row = self.rows.get(place_id)
        if row is None:
            return None
        out = dict(zip(FINAL_COLUMNS, copy.deepcopy(row)))
        out["published_at"] = str(self.published_at[place_id])
        return out

    def set_mentions(self, place_id, mentions):
        """Test helper: a published row for place_id whose mentions are exactly `mentions` (raw, may be malformed)."""
        row = list(self.rows.get(place_id) or (place_id, None, None, None, 0, [], [], [], [], [], [], []))
        row[FINAL_COLUMNS.index("mentions")] = mentions
        self.rows[place_id] = tuple(row)
        self.published_at.setdefault(place_id, self.runs)

    def published_mentions(self):
        mentions = FINAL_COLUMNS.index("mentions")
        return {(pid, m["clip_id"]) for pid, row in self.rows.items() for m in row[mentions] or []
                if isinstance(m, dict) and isinstance(m.get("clip_id"), str)}

    def update_team_fields(self, place_id, fields, expected_published_at):
        """Like FinalDatasetStore.update_team_fields: write only the 8 team columns, guarded by published_at.
        Returns ("ok", row), ("stale", current) or ("missing", None)."""
        row = self.rows.get(place_id)
        if row is None:
            return ("missing", None)
        current = str(self.published_at[place_id])
        if current != expected_published_at:
            return ("stale", current)
        self.runs += 1
        row = list(row)
        for c in FINAL_TEAM_SCALARS:
            row[FINAL_COLUMNS.index(c)] = text_or_none(fields.get(c))
        for c in FINAL_LIST_COLUMNS:
            row[FINAL_COLUMNS.index(c)] = list(fields.get(c) or [])
        self.rows[place_id] = tuple(row)
        self.published_at[place_id] = self.runs
        return ("ok", self.get(place_id))


class BrokenStore:
    """A store whose database does not answer."""
    def __init__(self, error):
        self.error = error

    def get(self, key):
        raise self.error

    def all(self):
        raise self.error


class StoredClip:
    """One clip in a FakeClipStore, read like the file it replaces: read_text, read_bytes, write_text."""
    def __init__(self, store, clip_id):
        self.store, self.clip_id = store, clip_id

    def read_text(self, encoding="utf-8"):
        return json.dumps(self.store.clips[self.clip_id], ensure_ascii=False, indent=2)

    def read_bytes(self):
        return self.read_text().encode()

    def write_text(self, text, encoding="utf-8"):
        self.store.save(json.loads(text))


class FakeCursor:
    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False


class FakeConn:
    """A connection whose transaction is a snapshot of both stores, put back when the block raises."""
    def __init__(self, clips, places):
        self.clips, self.places = clips, places

    @contextlib.contextmanager
    def transaction(self):
        before = copy.deepcopy((self.clips.clips, self.places.places))
        try:
            yield
        except BaseException:
            self.clips.clips.clear()
            self.clips.clips.update(before[0])
            self.places.places.clear()
            self.places.places.update(before[1])
            raise

    def cursor(self):
        return FakeCursor()


def connect(clips, places, matching):
    """Give both fakes one shared fake connection and make matching's write_place / write_field_changes write into them,
    so match (apply) and new place can be tested offline, including the one-transaction rule."""
    clips.conn = places.conn = FakeConn(clips, places)
    matching.write_place = lambda cur, place: places.save(place)
    matching.write_field_changes = lambda cur, clip_id, changes: clips.save_fields(clip_id, changes)
