"""Offline checks for the review page's own logic with SEVERAL places in a clip (tvna/web/static/review.js run in node, no
browser): each place's step, the clip's step, which place opens next, which clip comes next, real ids.
Not checked here: how the page looks (open it in a browser for that)."""
import json
import shutil
import subprocess
import sys
from pathlib import Path

PIPE = Path(__file__).resolve().parent.parent
results = []
def check(name, cond, detail=""):
    results.append(bool(cond))
    print(("PASS " if cond else "FAIL ") + name + ("" if cond else f"\n     {detail}"))

node = shutil.which("node")
if not node:
    check("node is installed (needed to run the page's logic)", False, "install node, then run this file again")
else:
    run = subprocess.run([node, str(PIPE / "tests/page_logic.js")], capture_output=True, text=True, timeout=60)
    try:
        answers = json.loads(run.stdout.strip().splitlines()[-1])
    except (ValueError, IndexError):
        answers = None
    check("the page's code loads and runs in node", answers is not None, run.stdout + run.stderr)
    for name, ok in (answers or {}).items():
        check(name, ok is True)

print(f"\n{sum(results)}/{len(results)} passed")
sys.exit(0 if results and all(results) else 1)
