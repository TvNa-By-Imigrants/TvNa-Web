"""Offline checks for the shared DB helpers in tvna/common.py: no connection, no network.

database_url() picks the URL (given -> environment -> .env) and exits with the setup message when
there is none; connect_db() hands it to psycopg with connect_timeout=15 and imports psycopg only
when it is called.
"""
import os
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

PIPE = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(PIPE))
import tvna.common as tc  # noqa: E402

WORK = Path(tempfile.mkdtemp(prefix="tvna-test-common-"))
ENV = WORK / ".env"
MISSING = "DATABASE_URL is not set. Put it in .env (see .env.example) or pass --database-url."
results = []


def check(name, cond, detail=""):
    results.append(cond)
    print(("PASS " if cond else "FAIL ") + name + ("" if cond else f"\n     {detail}"))


def exits_with(fn):
    """What sys.exit() was given, or "no exit" when the call returned normally."""
    try:
        fn()
    except SystemExit as e:
        return e.code
    return "no exit"


# A. where the URL comes from: given -> environment -> .env; no URL at all exits with the setup message
os.environ["DATABASE_URL"] = "postgresql://env@host/envdb"
check("A1 an explicit URL wins over DATABASE_URL",
      tc.database_url("postgresql://given@host/db") == "postgresql://given@host/db")
check("A2 DATABASE_URL is used when no URL is given",
      tc.database_url() == "postgresql://env@host/envdb")

saved_env_file = tc.ENV_FILE
tc.ENV_FILE = ENV
ENV.write_text("DATABASE_URL=postgresql://dotenv@host/envdb\n", encoding="utf-8")
os.environ.pop("DATABASE_URL", None)
check("A3 .env is used when the environment has none",
      tc.database_url() == "postgresql://dotenv@host/envdb")

ENV.write_text("GEMINI_API_KEY=x\n", encoding="utf-8")
os.environ.pop("DATABASE_URL", None)
check("A4 no URL anywhere: exits with the setup message", exits_with(tc.database_url) == MISSING,
      exits_with(tc.database_url))

ENV.write_text("DATABASE_URL=\n", encoding="utf-8")
os.environ.pop("DATABASE_URL", None)
check("A5 an empty DATABASE_URL counts as missing", exits_with(tc.database_url) == MISSING,
      exits_with(tc.database_url))

tc.ENV_FILE = saved_env_file
os.environ.pop("DATABASE_URL", None)


# B. connect_db: one call to psycopg.connect with the URL and a 15 s timeout; psycopg stays lazy
class FakePsycopg:
    def __init__(self):
        self.calls = []

    def connect(self, url, **options):
        self.calls.append((url, options))
        return "a connection"


fake = FakePsycopg()
real = sys.modules.get("psycopg")
sys.modules["psycopg"] = fake
try:
    got = tc.connect_db("postgresql://given@host/db")
finally:
    if real is None:
        del sys.modules["psycopg"]
    else:
        sys.modules["psycopg"] = real
check("B1 connect_db: psycopg gets the URL, connect_timeout=15 and the keepalives",
      got == "a connection" and fake.calls == [("postgresql://given@host/db", {"connect_timeout": 15, "keepalives": 1, "keepalives_idle": 30,
                                                    "keepalives_interval": 10, "keepalives_count": 3})],
      fake.calls)

probe = subprocess.run([sys.executable, "-c", "import sys, tvna.common; print('psycopg' in sys.modules)"],
                       cwd=PIPE, capture_output=True, text=True)
check("B2 importing tvna_common does not import psycopg", probe.returncode == 0 and probe.stdout.strip() == "False",
      probe.stderr or probe.stdout)

class OneClip:
    def get(self, clip_id):
        return {"clip_id": clip_id} if clip_id == "PP-001" else None


def load_error(clip_id):
    try:
        tc.load_clip(OneClip(), clip_id)
    except tc.ClipError as e:
        return str(e)


check("L1 load_clip: gives the clip for a known id", tc.load_clip(OneClip(), "PP-001") == {"clip_id": "PP-001"})
check("L2 load_clip: unknown id says run stage 1", load_error("PP-002") == "No clip PP-002 in the database. Run stage 1 first.")
check("L3 load_clip: bad id (path, empty) says what an id looks like",
      all("is not like PP-001" in (load_error(x) or "") for x in ("data/clips/PP-001.json", "")))

print(f"\n{sum(results)}/{len(results)} passed")
shutil.rmtree(WORK, ignore_errors=True)
sys.exit(0 if all(results) else 1)
