#!/usr/bin/env python3
"""Run stages 1-4 on a text file of TikTok links (one link per line).

Stage 1 makes the clips; the new clip ids it prints go to stages 2, 3 and 4 in order. A stage that fails stops the run.
Every stage is safe to run twice. A link already in the database is a duplicate in stage 1, so its clip is not run again:
for those, run the stages by hand with the clip ids.

Usage:
    python scripts/run_links.py links.txt
    python scripts/run_links.py              # uses links.txt
"""
import re
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
STAGES = ["stage2_get_audio", "stage3_transcribe", "stage4_extract_places"]
NEXT_LINE = re.compile(r"^Next: python -m tvna\.stages\.stage2_get_audio (.+)$")


def stage_command(name: str) -> list:
    return [sys.executable, "-m", f"tvna.stages.{name}"]


def run_stage1(links: Path) -> tuple:
    """(exit code, new clip ids). Stage 1's output is shown as it comes."""
    proc = subprocess.Popen([*stage_command("stage1_new_clip"), "--from-file", str(links)],
                            cwd=ROOT, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
    ids = []
    for line in proc.stdout:
        print(line, end="", flush=True)
        found = NEXT_LINE.match(line.strip())
        if found:
            ids = found.group(1).split()
    return proc.wait(), ids


def main():
    links = Path(sys.argv[1] if len(sys.argv) > 1 else "links.txt")
    if not links.is_file():
        sys.exit(f"No such file: {links}")

    print("== Stage 1: new clips ==", flush=True)
    code, ids = run_stage1(links.resolve())
    if not ids:
        sys.exit("No new clips created, so nothing to run. (Duplicates are skipped.)" if code == 0
                 else "Stage 1 failed and created no clips. Stopped.")
    if code:
        print("\nStage 1 reported a problem (see above); continuing with the clips it created.", flush=True)

    for script in STAGES:
        print(f"\n== {script} ({len(ids)} clips) ==", flush=True)
        if subprocess.run([*stage_command(script), *ids], cwd=ROOT).returncode:
            sys.exit(f"\n{script} failed. Stopped. Fix it, then run the rest by hand with these clip ids:\n"
                     f"  {' '.join(ids)}")

    print(f"\nDone: {len(ids)} clips through stage 4. Next: python -m tvna.web.app")


if __name__ == "__main__":
    main()
