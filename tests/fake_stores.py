"""In-memory stand-ins for DbStore and PlaceStore (same calls, deep copies like a database), for the offline app tests."""
import contextlib
import copy
import json

from tvna_common import name_key


class FakeClipStore:
    def __init__(self):
        self.clips = {}

    def get(self, clip_id):
        return copy.deepcopy(self.clips.get(clip_id))

    def all(self):
        return [copy.deepcopy(self.clips[k]) for k in sorted(self.clips)]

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


def connect(clips, places, s5c):
    """Give both fakes one shared fake connection and make stage 5c's write_place / write_clip write into them,
    so match (apply) and new place can be tested offline, including the one-transaction rule."""
    clips.conn = places.conn = FakeConn(clips, places)
    s5c.write_place = lambda cur, place: places.save(place)
    s5c.write_clip = lambda cur, clip: clips.save(clip)
