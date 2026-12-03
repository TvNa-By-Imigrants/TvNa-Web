# Plan: move all stages to the dev DB, one step at a time

## Context
Decided 2026-12-03 (`docs/decisions.md`): the dev Postgres (`tvna` schema) is the source of truth. No files fallback, IDs made locally, `DATABASE_URL` required. Built already: `db/store.py` `DbStore` (clips: `get`, `all`, `find_by_video`, `save`), migration 001, `db/import_dev.py`. Every stage still reads/writes files.

Saved after approval as `docs/plan-stage-db.md`.

**Progress:** step 0 ✅ · step 1 ✅ (2026-12-03) · step 2 ✅ (2026-12-03) · step 3 ✅ (2026-12-03) · step 4 ✅ (2026-12-03, real 1-link gate passed 2026-12-03) · step 5 ✅ (2026-12-03, 5a removed, 5b ported) · step 6 ✅ (2026-12-03, offline tests 971/971) · step 7 ✅ (2026-12-03, offline only; no real DB run yet; `test_stage5c_app.py` fails until steps 9-10) · step 8 ✅ (2026-12-03, offline only; no real DB run yet; publish in the review app fails until step 10) · steps 9-10 next.

## How we work (gate rule)
- **One step per session. Each step ends with a STOP: I show what changed and what to check, then wait for your OK.** I do not start the next step, and I do not push, until you say so.
- Before each step I show a short plan for that step only and wait for your OK to start it.
- Each step: read the stage + its test, replace file I/O with the store, rewrite the test with a fake store, update README/field guide for that stage, `docs/decisions.md` status line, memory + handover note, run `python tests/run_all.py`.
- Behaviour never changes: same messages, exit codes, run-twice safe, no extra API calls, "skip if done" tested with filled / null / "" / missing key.

## Steps

**Step 0 - Shared helper** (small, ✅ done 2026-12-03)
- `connect_db()` in `tvna_common.py` (loads `.env`, needs `DATABASE_URL`, lazy `psycopg` import, no `DbStore` import: circular). `db/import_dev.py` reuses it.
- Decided here: stages take **clip ids** instead of file paths (`run_each`, `Next:` lines), ids only, no path fallback. Needs your OK (changes the command line) — OK given 2026-12-03.
- Done when: tests pass; nothing else changed.

**Step 1 - Stage 1 Collect** (`stage1_new_clip.py`, `tests/test_stage1.py`) — ✅ done 2026-12-03
- Duplicate check = `store.find_by_video`; create = `store.save`; drop `--clips-dir`. Keep short-link expansion, `--from-file`, `--check-only`, report text.
- Done when: tests pass offline; one real link twice on the dev DB (second = Duplicate). Ask before the real DB write.

**Step 2 - Stage 2 Audio** (`stage2_get_audio.py`) — ✅ done 2026-12-03
- `get`/`save` by id. Audio stays in `data/audio/`; DB keeps `audio_file`. Cover upload unchanged.

**Step 3 - Stage 3 Transcribe** (`stage3_transcribe.py`) — ✅ done 2026-12-03
- `get`/`save`; keep skip-if-done checks.

**Step 4 - Stage 4 Extract** (`stage4_extract_places.py`) — ✅ done 2026-12-03 (offline tests; gate passed 2026-12-03: 1 link, stages 1-4, each run twice)
- `get`/`save` with `fields` rows, `place_id` stays null (no place FK yet). `data/gemini_answers/` stays files, never edited.
- Gate after step 4: real bulk-style check, 1 link through stages 1-4, each run twice (ask first).

**Step 5 - Stage 5a Dedupe + 5b Validate** — ✅ done 2026-12-03 (offline tests)
- 5a removed (stage 1 already refuses duplicates; the user's choice). 5b takes clip ids or reads `store.all()`, changes nothing. Stage 4's `Next:` points to 5b.

**Step 6 - Places in the DB** (`PlaceStore` in `db/store.py` + test) — ✅ done 2026-12-03 (offline tests, `tests/test_stage_place_store.py`)
- `get`, `all`, `save` (place + aliases + photos), name/alias lookup. Same dict as the place file. No stage uses it yet.

**Step 7 - Stage 5c Match** (`stage5c_match_places.py`) — ✅ done 2026-12-03 (offline tests; real gate not run yet)
- Clips via `DbStore`, places via `PlaceStore`. Save the place first, then the clip field (FK), one transaction.

**Step 8 - Stage 5d Photos + Stage 6 Build**
- Photos rows via `PlaceStore`. Stage 6 reads DB, still writes `data/results/final_dataset.json` (snapshot for stage 7).

**Step 9 - Review app, read paths** (`review_app.py`) — ✅ done 2026-12-03 (offline tests; write paths red until step 10)
- Replace `load_json` / `load_places` / `glob` reads with the stores. Drop `--clips-dir`, `--places-dir`.

**Step 10 - Review app, write paths** — ✅ done 2026-12-03 (offline tests 975/975; real write run + browser check still to do)
- Verify/reject, new place, match, photos, publish (still calls stage 6).

**Later - Stage 7 prod publish (Track A)**: blocked on prod credentials. Not in this plan.

## Open points (asked at the step where they matter)
1. Clip ids instead of file paths: step 0.
2. Pipeline is split between steps (e.g. stage 1 on DB, stage 2 on files): finish steps 1-4 before any real bulk run.
3. No unique index on `source_video_id` (`duplicate_of` clips share an id): two people adding the same new link in the same second could both insert. Accept for now.
4. Where "published" lives: keep the `final_dataset.json` snapshot until step 9.
5. Old clips without `video_id`: skipped (fresh start).

## Verify
- Every step: `python tests/run_all.py` -> `Total: N/N passed` (offline).
- After step 4 and after step 10: one real run on the dev DB (ask first).
