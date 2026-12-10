# TVNA pipeline: decisions

Key choices and why, newest first. Older decisions (before 2026-11-17) are still only in the README and the field guide. TODO: move them here.

---

## 2026-12-08: No "clips disagree" warning for category

**Decision:** stage 6 warns about clips disagreeing only on `price_range` and `opening_hours`, not `category`.

**Why:** `category` is a list since 2026-12-04, so one clip with "restaurant" and "cafe" was reported as a disagreement.

## 2026-12-08: Shared logic is out of the stage files

**Decision:** logic used by more than one place lives in `tvna/checks.py`, `tvna/transcript.py`, `tvna/matching.py` and `tvna/dataset.py`. A stage file holds only its command (arguments, database, report). Shared code and the review app do not import from `tvna/stages/`; the app still runs stage 6 as a command to publish.

**Why:** the app and `review.py` borrowed functions from inside stage files. Move only: no change in behaviour.

## 2026-12-08: Stage 6 writes only the database

**Decision:** stage 6 (and the Publish button) writes `tvna.final_dataset` only. `data/results/final_dataset.json` is no longer written; `--output` and the review app's `--dataset` are removed. With clip ids stage 6 is a preview and writes nothing. The old file stays in the repo, not updated. `data/gemini_answers/` stays as files.

**Why:** the file was built from the clips, so it did not have the team's Compare box edits and could differ from the table.

## 2026-12-07: Code moved into the `tvna/` package

**Decision:** all Python code is in `tvna/` (`stages/`, `web/`, `db/`, plus `common.py`, `review.py`, `photos.py`); the page files are in `tvna/web/static/`; helper scripts are in `scripts/`. Commands are now `python -m tvna.stages.<name>`, `python -m tvna.web.app` and `python -m tvna.db.import_dev`, run from the repo root. Older entries use the old file names.

**Why:** about 13 code files sat side by side in the top folder. Move only: no change in behaviour or data shapes.

## 2026-12-06: Photos of a published place live in the Compare box (new key `place_published`)

**Decision:**
- `/api/clips` has a new per-place key **`place_published`**: true when the place's real `place_id` has a row in `tvna.final_dataset` (any clip), else false. It is derived from the same set as `published` (this clip's mention is on the row), so no new SQL; `published` is unchanged.
- The Photo look-back shows no "Add photos" for such a place, only a hint that photos are in the Match step. The Match look-back button "Edit place details" stays for every matched place (a place with no row just skips the box).
- The Compare box has a photo strip (the place's `tvna.photos`, small previews, click to enlarge, **Add photo** opens the Photo window, max 5). A new photo reaches the row at the next Publish. Closing the Photo window while a Compare box is open reloads only the strip, so unsaved edits are kept.
- Kept on purpose: the Photo step itself still lists a place with 0 photos even if it has a row (it must get a photo or Publish drops it).

**Status:** built offline; browser check still to do. `run_all` 1261/1261.

---

## 2026-12-06: Compare box sits in the Publish step; a clip is "published" only when its own mention is on the place

**Decision:**
- The Compare box is shown in the **Match step**, right after the team clicks "same place" (an existing place): the page stays on Match, shows the two columns side by side, and a **Continue** button moves on (Photo is skipped when the place has photos, then Publish). Optional; a place with no published row skips it. Continue is blocked while there are unsaved edits. (First built in the Publish step by a misreading of the answer; moved the same day.)
- Lists allow **add and remove**. Editing `google_maps_url` in the row does **not** change the `places` record used for matching. The box reads and saves the row in `tvna.final_dataset` directly (no JSON).
- **Done rule changed:** a clip's place is "published" when this clip's `clip_id` is in the place's `mentions` in the dataset, not when the `place_id` is there. Before, a new clip on an already-published place was "done" at once and never reached Publish, so its mention was not published until someone else ran Publish.
- The review list reads "published" from `tvna.final_dataset` (the table), never from `data/results/final_dataset.json`. (First built reading the JSON file by mistake: it was empty, so every clip came back as Ready. Fixed the same day.)

**Layout (2026-12-06, later):** the box is compact. Header = title + Save changes (top right). Left = editable boxes (category uses the Clean tick-box drop-down); right = read-only boxes, green when the clip has something new (copy by hand). Google Maps link hidden (sent unchanged). No Copy all / Undo / Add / x buttons. The Match look-back has "Edit place details" (opens the box). Not decided yet: hiding "Add photos" in the Photo look-back for places that already exist (needs a published-place flag in the clip list = data-shape change, ask first).

**Status:** Compare parts 2 (routes) and 3 (box) built, offline tests only; browser check on a practice copy still to do. Also fixed: a failed second connect in `reconnect()` no longer leaves the clip and place stores on different connections (both swap, or neither).

---

## 2026-12-05: Team shapes a published place's fields in the review app (Compare box)

**Decision:**
- A place's row in `tvna.final_dataset` is the master for its 8 shown fields once the row exists: `place_name`, `category`, `price_range`, `area`, `area_description`, `google_maps_url`, `opening_hours`, `menu_items`.
- **Stage 6 on Publish:** a place with **no row yet** gets one built from the clips, as before. A place that **already has a row** keeps its 8 fields unchanged; Publish only refreshes `popularity`, `mentions` and `photos` on it. Running Publish twice still changes nothing.
- **Unpublish keeps the old rule:** a place that loses its last photo or its `verified` status has its row deleted, and the team's edits go with it. Published again later, the row is rebuilt from the clips.
- **Later fixes in Clean do not change a published row.** The team changes a published place only through the Compare box.
- **Compare box (review app, Match step):** shows only for a clip matched to a place that **already has a row**. Optional — the clip can leave Match without comparing. Two columns per field (*Place now* = the final row, *This clip says*), new clip values highlighted; per-field Copy, per-item tick for the lists, "Copy all new", and hand edit. Saves the `final_dataset` row only (version-guarded by `published_at`; a stale save gets a 409).
- **Images in Compare:** small previews, click to open a bigger view; a button uploads or pastes a new image, reusing the Photo window (max 5). A new image goes to `tvna.photos`, so it reaches the row at the next Publish. No hardcoded image.
- **Photo step is skipped** for a clip matched to a place that already has photos.

**Why:** today stage 6 rebuilds every `final_dataset` row from the clips on every Publish, so a team edit (a typo fix, a removed wrong item, a value no clip says) is overwritten on the next run. The team needs to shape a place from more than the first clip — e.g. clip 1 gives the name, clip 2 adds the menu — and keep that choice. Making the final row the master after its first publish keeps the team's work and keeps stage 6 the only publisher.

**Open / next:** build in 5 parts — (1) stage 6 keeps existing rows' 8 fields; (2) server read+save Compare routes; (3) Match Compare box; (4) images in Compare; (5) docs + help + badge check. Data-shape change, so template/README/field guide/tests/DB migration updated with it.

**Status:** Part 1 done 2026-12-05 (offline only, not run on the dev DB). `plan_changes` in `db/store.py` now keeps an existing row's 8 team fields and refreshes only `popularity`, `photos`, `mentions` (new `FINAL_REFRESH_COLUMNS` / `FINAL_REFRESH_INDEX`); `published_at` moves only when one of the three changes, so Publish twice is still a no-op. A place with no row is still built from the clips; Unpublish still deletes the row. The JSON file is still rebuilt from the clips every run (legacy output), so it can diverge from the table on the 8 kept fields — the table is the master. Tests: `test_stage_final_store.py` B/C rewritten + `test_stage6.py` F6–F8, each keep/skip check at filled/null/""/missing, keep logic mutation-checked by hand (4 mutations caught); `run_all` 1183/1183. Parts 2–5 not started.

---

## 2026-12-05: Review sidebar keeps only the 4 step badges

**Decision:**
- The clip sidebar shows only the step badges: **Clean** (not verified yet), **Match** (verified, no real `place_id`), **Photo** (matched, no photo), **Ready** (can be published).
- Dropped for now: the red "Needs fixing" badge, the place-level To review / Problems badges, and the Done / Rejected badges.
- Later idea, not decided: two bug badges by who must act — **collect bug** (stages 1–4) and **cleaner bug** (stages 5–6).

**Why:** the team needs to see where a clip is first; the bug labels need a clear rule for who fixes what before they are shown.

---

## 2026-12-05: final_dataset table in the dev DB; the JSON importer is removed

**Decision:**
- `db/migrations/005_final_dataset.sql` creates `tvna.final_dataset` with the columns in `docs/database-plan.md` (`place_id` PK, `area` FK, `popularity`, five `text[]` fields, `photos`/`mentions` jsonb, `published_at`), rerunnable, GIN on `category`. Applied on the dev DB 2026-12-05 (empty until step 2).
- `db/import_dev.py` no longer imports the JSON files: it applies the pending migrations and prints them, and `--dry-run` lists the files without connecting. The row functions and INSERT statements stay in the file because `db/store.py` imports them.
- Why: since steps 9-10 the review app writes to the dev DB, so re-importing old JSON would overwrite the team's changes. The `--clips-dir` / `--places-dir` / `--areas` options are gone.
- Tests: the import-only checks (`read_places`, `read_clips`, `validate`) are removed; new checks cover 005 and the new dry run.

**Status:** step 1 of 3 done (migration + migrations-only importer); `run_all` 1084/1084. Stage 6 still writes `data/results/final_dataset.json` (step 2); the review app still reads "published" from that file (step 3).

**Note:** the dev DB already had an applied `005_add_clip_fields_sub_category` whose file is gone. Version names only need to be unique, so two `005_*` versions are fine.

---

## 2026-12-04: Stage 3 — a SAFETY answer is not a failure, but the backup model never runs

**Found** (bulk run, clip `PP-2baaf4b841f5490a87cf786b77182eaa`, @obsok.official): stage 3 said `Gemini returned no transcript` twice. The audio is fine (`mean_volume -16.9 dB`, `max_volume -0.1 dB`, 79.5 s, 16 kHz mono) and the clip has speech (Logbook Coffee). Same WAV, same prompt, two models:

- `gemini-3.8-flash` → `finish_reason: SAFETY`, `parts: []`, `text: ""`; `usage` still shows 1989 audio tokens processed, so the upload was fine.
- `gemini-3.6-flash` → normal transcript (14 lines).

**Why the backup model is not tried:** `generate_with_backup()` (in `tvna_common.py`) falls back only when a model is *busy* (429/5xx). A SAFETY block is a successful HTTP response, so it returns at once, and `transcribe()` (in `stage3_transcribe.py`) sees empty text and raises "no transcript".

**Workaround now, no code change:** `python stage3_transcribe.py <id> --model gemini-3.6-flash`.

**Planned fix (next time, not done):** in `transcribe()`, treat empty text (or `finish_reason` other than STOP, e.g. SAFETY) as "try the next model in the list" instead of failing — the same way "busy" already works. Tests: a fake response with SAFETY then STOP, and one blocked on every model (must still fail, nothing saved, no second API call on a rerun).

**Also for stage 3 debugging:** the script prints nothing about `finish_reason`, so this looked like a Gemini outage. Printing the reason when the text is empty would have shown it at once.

---

## 2026-12-03: Review app writes to the dev DB (step 10)

**Decision:**
- Write routes use `server.clips` / `server.places`: verify/reject save, place-id, new place, match, publish, photo add/remove/move. No `--clips-dir` / `--places-dir`, no file helpers left in `tvna_review.py`.
- "Changed meanwhile": inside `tr.clip_lock(clip_id)` (one lock per clip, replaces the file lock) the route re-reads the clip, and `tr.clip_version(clip)` must equal the `version` the page sent, else 409 (`review.changed_db`). `tr.save_review(store, clip, number, changes, areas)` keeps all the old checks and calls `store.save(clip)`.
- New place: `new_place_entry` + `remember`, then `s5c.write_all(places, entries, clips)` writes place and clip in ONE transaction (the same helper `match_clips` now uses).
- `POST /api/match` takes `{"clip_ids": [...] | null, "apply": bool}` (null or [] = every clip without `duplicate_of`, like `stage5c_match_places.py [ids]`). A bad or missing id is a 400 before anything changes. The dead `place_notes` key is gone from the answer (5c stopped returning it in step 7).
- Publish runs `stage6_build_final_dataset.py --areas ... --output ...` (no paths, no `--places-dir`).
- Photos: `tvna_photos.*(server.places, ...)`; a "changed" `PhotoError` is a 409.
- Page: clip and place id regexes match real ids (`PP-<hex>`, `tvna_p_<hex>`). The sidebar "My clips" From/To boxes are removed (they filtered by clip number, which hex ids do not have); the page never called `/api/match`.
- Texts: removed the file-era keys (`photo.no_place`, `photo.changed`, `api.id_no_file`, `api.broken_clip`, `api.not_clip`, `app.no_clips_dir`, `api.no_clip`, `api.bad_range`, `review.changed`, `review.cant_read`, `api.publish_no_clips`, `page.range_*`, `help.map.range_note`); added `review.changed_db`, `api.bad_clip_ids`. No new column, no migration, no change to the clip or place dict.

**Status:** step 10 done offline: `run_all` 975/975. Mutations on the version check, the id check, the duplicate skip, the one-transaction write and the publish arguments were each caught. Not done: a real write run on the dev DB and a browser check (both asked before). Open: `write_place` deletes and re-inserts aliases/photos, and the photo re-read check is not locked (one person at a time).

---

## 2026-12-03: Review app reads the dev DB (step 9)

**Decision:**
- `ReviewServer(port, clips, places, areas_file, ...)` takes a `DbStore` and a `PlaceStore`; `main()` opens them with `clip_store` / `place_store` (autocommit). `--clips-dir` and `--places-dir` are gone; `--dataset` stays. A DB error at start says `Database error: ... Stopped.`; during a read it is a 503 with a plain message (`api.db_error`).
- Read routes use the stores: clip list (`all()`; a clip with `duplicate_of` is hidden, like the old `duplicates/` folder), one clip (`clip_of`: `get`, 404 for a missing or `duplicate_of` clip, 422 while stage 4 has not run), "same place?" search and photo counts (`places.all()`), photo page (`tvna_photos.get_place`).
- The `version` of a clip is `tvna_review.clip_version(clip)` (hash of the clip dict as sorted JSON; the old one hashed the file). Step 10 uses it for the "changed meanwhile" check.
- Clip ids use `tvna_common.CLIP_ID` (`PP-` + lowercase letters/digits), so the real `PP-<uuid hex>` ids work; the list is in database order (`clip_id`).
- A broken clip file can no longer happen, so the list has no per-clip "error" entry any more.
- New text keys: `api.no_clip_db`, `api.db_error`. No new column, no migration, no change to the clip or place dict.

**Status:** step 9 done offline. Real read-only check on the dev DB: list (2 clips), places search, photo page of `tvna_p_68e60fcc...`, clip without places (422): OK. `run_all` 872/885 (+ `test_stage5c_app.py`, `test_stage5d_app.py` crash at their first write call). Was red until step 10 (now fixed), all through write routes (they still use `server.clips_dir` / `places_dir`, which are gone, so they answer 500): verify/reject save, new place, place-id, match, publish, photo add/remove/move. Known for the page (not changed): `review/review.js` still reads clip ids as `PP-[0-9]+` (line ~138) and place ids as `tvna_p_[0-9]{4,}` (line 10), so real ids may not open from the page.

---

## 2026-12-03: Stages 5d (photos) and 6 (build) on the dev DB (step 8)

**Decision:**
- New `tvna_photos.py`: `get_place`, `add_photo`, `peek_photo`, `remove_photo`, `move_photo` on a `PlaceStore` (photos are saved in the place dict's `photos`, via `store.save`). Photo rules and messages are the ones in `tvna_review.py` (imported, not copied), except the file/git wording. The file-based copies in `tvna_review.py` stay for the review app until step 10, then they are deleted (short-lived duplicate of the `add_photo` body, on purpose: `tvna_review.py` and `review_app.py` are not touched in step 8).
- The old "file changed while uploading" check is now: re-read the place before saving; if its photos changed (or the place is gone) nothing is saved (`photo.changed_db`). The window between that read and the save is tiny; `write_place` still deletes and re-inserts photos (one person at a time).
- `stage5d_add_photo.py <place_id> ...` and `stage5d_check_photos.py` use `place_store(connect_db)`; `--places-dir` is gone; a DB error says `Database error: ... Stopped the run.`; the `Next:` line has no git/commit (`cli.next_check_db`).
- `stage6_build_final_dataset.py [PP-id ...]`: clip ids, none = every clip that is not `duplicate_of` (the old glob never had `data/clips/duplicates/`). A bad id stops before any build. Still writes `data/results/final_dataset.json` (snapshot for stage 7), same record shape and warnings; labels use the clip id (`PP-001 "Name"`, no `.json`); wording that named a place file or git now says "in the database". A clip without `clip_id` can no longer happen (primary key), so the file-name fallback is gone.
- Stage 5c's `Next:` is `python stage6_build_final_dataset.py`.
- New text keys in `review/texts_en.json`: `photo.no_place_db`, `photo.changed_db`, `cli.next_check_db` (old keys stay for the review app).

**Status:** step 8 done offline (`tests/test_stage5d.py` 62/62, `tests/test_stage6.py` 66/66). Real gate passed 2026-12-03 on place tvna_p_68e60fcc... (clip PP-fb460817...): photo added twice (2nd refused as a duplicate), stage 6 built twice (same file, same report). Review app breaks (steps 9-10): publish calls stage 6 with file paths and `--places-dir` (`test_stage5b_app.py` 3d fails, 2 checks); "Match my clips" (`test_stage5c_app.py`, since step 7); the photo and place pages still read `data/places/` files.

---

## 2026-12-03: Stage 5c matches on the dev DB (step 7)

**Decision:**
- `match_clips(clips, places, areas, apply)` takes clip dicts and a `PlaceStore`. Matching rules and report groups are unchanged. With `apply`, changed places then changed clips are saved with `write_place` / `write_clip` in ONE transaction, so a clip never points at a missing place. `apply=False` changes nothing.
- `stage5c_match_places.py [PP-id ...]`: clip ids (none = every clip). `--places-dir`, `--old-places`, the places.json migration and `OLD_PLACES_FILE` are gone (old places are archived, not imported). A bad id stops the run before any change. DB error: `Database error ... Stopped the run.`
- Report text: `PP-010  "Name"` (no `.json`); a missing place says `has no place in the database`. The `Next:` line has no git, only the stage 6 line. No git pull/push for 5c: the DB is shared.

**Status:** step 7 done offline (`tests/test_stage5c.py` 98/98, `run_all` 928/928). No real DB run yet. `review_app.py` still passes file paths to `match_clips`, so "Match my clips" and `tests/test_stage5c_app.py` fail until steps 9-10.

---

## 2026-12-03: Stage 5a (dedupe) removed; stage 5b reads the dev DB

**Decision:**
- `stage5a_dedupe_clips.py` and its test are deleted. Stage 1 already refuses a video that is in the DB (`find_by_video`), and `clip_id` is the primary key, so the "copied file" case 5a caught cannot happen any more.
- `stage5b_validate_clips.py [PP-id ...]` reads clips from the dev DB (`load_clip` per id, or `store.all()` with no ids) and changes nothing. A bad id or missing clip is a problem line (exit 1). `check_place` / `still_to_do` are unchanged (the review app imports them).
- Stage 4's `Next:` line is now `python stage5b_validate_clips.py <ids>`.
- The `duplicate_of` column and store field stay in the schema; nothing sets them now.

**Why:** a second duplicate check on the same shared DB adds no safety, and a stage that deletes or moves rows is risk without benefit.

**Status:** step 5 of `docs/plan-stage-db.md` done (offline tests 943/943; no real DB run for 5b yet). 5c–6 and the review app still read files; step 6 (`PlaceStore`) is next.

**Step 6 status (2026-12-03):** `PlaceStore` (`get`, `all`, `save` = place + aliases + photos in one transaction, `find_by_name` by `name_key`) is in `db/store.py` with `tests/test_stage_place_store.py` (offline, total 971/971). It returns the place-file dict; no new column, no migration. No stage uses it yet; step 7 (stage 5c) is next.

---

## 2026-12-03: Stages take clip ids, not file paths; one shared DB connection helper

**Decision:**
- After the DB move every stage takes **clip ids** (`PP-<uuid hex>`), not file paths: `python stage2_get_audio.py PP-...`. `run_each` prints ids in its summary, its `Next:` line and the "try only the failed clips again" command; `--clips-dir` is dropped (stage 1 first).
- `tvna_common.database_url()` and `connect_db()` are the only way a stage opens the dev DB: `.env` loaded, `DATABASE_URL` required (else the setup message), `psycopg` imported lazily, `connect_timeout=15`. `db/import_dev.py` reuses them.
- Stage 1's duplicate message names the clip id. The old "(in duplicates/)" suffix goes: an archived duplicate is a row with `duplicate_of`, not a folder.

**Why:** the DB is the source of truth, so the clip id is the one stable handle for a clip; a file path only makes sense while files are the store, and `data/clips/duplicates/` stops being a place.

**Status:** steps 0–4 of `docs/plan-stage-db.md` done: helper, then stages 1–4 on the dev DB (stage 1 also checked for real: same link twice gives `Duplicate`; stages 2–4 offline tests, then the real gate below). Stage 4 saves `extraction` + `fields` rows (`place_id` null); `data/gemini_answers/` stays files. Stage 5a–6 still read files; step 5 is next. The real gate passed on 2026-12-03: 1 link through stages 1–4, each run twice; the second runs skipped with no API call. The test clip `PP-fb460817…` stays in the dev DB. `clip_store(connect)` lives in `db/store.py`, shared by stages 2–4.

---

## 2026-12-03: Start fresh; stages 1-4 will write straight to the dev DB (changes the "files are the source of truth" line below)

**Decision:**
- No backfill. The 7 clips, 2 places, audio and final dataset from before are archived in `data/_archive/2026-12-03-before-bulk/` and are not imported. Next work is a bulk run (10-100 links, stages 1-4).
- Stages 1-4 will load and save clips in the dev DB, not in `data/clips/*.json`. The DB becomes the source of truth; `db/import_dev.py` is only a one-off backfill tool.
- `db/store.py` is the access layer: it hands a stage the same clip dict the JSON file had. `fields` is `null` until stage 4 has run (an extraction value is set), then a list, possibly empty.
- Schema changes are numbered files in `db/migrations/`, each applied once (recorded in `tvna.schema_migrations`).
- No files mode kept next to the DB mode (confirmed by the user): the pipeline needs `DATABASE_URL` to run.

**Why:** several people running bulk batches need one shared place to check "is this video / place already there", without `git pull` and merge conflicts.

**Status:** stages 1-2 now use the dev DB (steps 1-2 done); stages 3-4 still read/write files. The dev DB was cleaned on 2026-12-03: the 6 archived clips and 2 places were removed, so only the new batch clip `PP-bfc138f1…` remains (`areas` keeps the 14 districts). `tvna.schema_migrations` is absent and was left as is; the next `db/import_dev.py` run creates it and re-runs 001 (rerunnable).

---

## 2026-12-03: The pipeline gets a dev Postgres mirror (supersedes "not our own DB")

**Decision:**
- The git JSON files stay the **source of truth**. A dev Postgres database mirrors them in the `tvna` schema on `tvna-research` (`15.204.112.214:5433`), separate from other research projects on that server.
- IDs stay **locally generated** by the pipeline (`PP-<uuid hex>`, `tvna_p_<uuid hex>`). The database never mints an ID.
- B0–B2 are done: `db/migrations/001_initial.sql` (six tables, rerunnable) and `db/import_dev.py` (idempotent upsert). The review app reads/writes it in B3/B4 behind a flag, falling back to files when `DATABASE_URL` is not set.
- The prod database (website-facing subset) is **Track A**, still blocked on the friend's prod credentials. Publish remains the only path to prod.
- `data/clips/duplicates/` is imported only when its `clip_id` is unique; an archived copy that shares the kept clip's id is skipped.

**Why:** the review app needs joins and writes that files handle awkwardly at this size, and the same IDs must travel file → dev DB → prod DB → website. Keeping the files as the source of truth means the team can still work offline and git stays the review trail.

**Supersedes:** the 2026-11-29 decision "How we join to the team's database later (stage 7), not our own DB". That decision's field mapping and upsert-by-`place_id` idea still apply to prod; the "we do not build our own database" part is replaced by the dev mirror.

---

## 2026-11-30: Review page is ONE page — one clip through all steps (replaces the 4 separate pages)

**Decision:**
- The review page is **one page** (`review/index.html` + `review/review.js`), not a page per stage. A sidebar lists the clips; you pick one and take it through its **current step only**, in order: **Clean** (5b) → **Match** (5c) → **Photo** (5d) → **Publish** (6). The detail pane shows just that step's work (the Clean form, the Match suggestions, the Photo window, or the Publish button).
- A clip's **current step** = the earliest unfinished step across its places: a place needs Clean until verified or rejected; a verified place needs Match until it has a real `place_id`; a matched place needs Photo until its place file has ≥1 photo; then it is ready to Publish. A clip with only rejected places is done after Clean.
- **"Published" is read from `final_dataset.json`** (a place is published when its real `place_id` is a record there). No data-shape change to clip files. A clip leaves the sidebar only once all its verified places are published.
- **Publish builds the whole dataset.** The per-clip "Publish" button runs stage 6 (`POST /api/publish`, which runs `stage6_build_final_dataset.py` to `--dataset`); it makes no new place and is safe to run twice. Finished clips then drop off.
- **"New place" (Match) creates a real place now.** It calls `POST /api/clips/PP-NNN/places/N/new-place`, which mints the next `tvna_p_XXXX` and writes the place file + the id into the clip (shared helper `new_place_entry` in stage 5c). Before, the page only wrote the string `"new"`, so Photo and Publish could not proceed.
- `/api/clips` now also returns, per place, `photo_count` and `published`, so the sidebar can show each clip's step. The server takes `--dataset` (default `final_dataset.json`).
- **No manual labels.** An earlier "Later"/"Stuck" idea was dropped: "Later" duplicated the existing **Hold** action (Hold sets a place to `needs_review`, which keeps it on the Clean step to revisit). The computed step badges (Clean/Match/Photo/Ready) plus a "Needs fixing" badge already show which clips need attention.
- **Look:** the page is restyled after bridgemind.ai — a dark theme, headings in **Sora** and body in **Inter** (both **self-hosted** in `review/fonts/`, because the page is served under a strict `default-src 'self'` policy and loads nothing from the web; `.woff2` was added to the server's served types). Khmer text falls back to the system Khmer font.

**Why:** the team wanted to finish one clip end-to-end in one place, in pipeline order, instead of hopping between four pages. Reading "published" from the dataset keeps the clip files unchanged and makes "done" mean "actually on the website".

**Replaces:** the short-lived 4-page design (`index.html` clean-only, `match.html`, and planned `photos.html`/`publish.html`); `match.html`, `clean.js` and `match.js` were retired, their logic folded into `review.js`.

---

## 2026-11-29: Review page "Photos" (stage 5d, R5): in-browser photo management

**Decision:**
- Reviewers can view, add, reorder and remove place photos directly on the review page via a Photo Modal accessible from the Match report (new and matched places), place suggestions, and the place review header.
- **Three ways to add a photo:**
  1. Direct file upload via file picker (`<input type="file">`);
  2. Drag & drop image files into the upload dropzone;
  3. Direct clipboard paste (`Ctrl+V` / `Cmd+V`) from anywhere when the modal is open (useful for screenshots or copied web photos);
  4. Paste direct image URL.
- **Photo upload API (`POST /api/places/<place_id>/photos`):** accepts JSON with `data` (base64 DataURL for files and clipboard pastes) or `url` (for remote links), plus `source` and `credit`. The server decodes base64 into a temp file and delegates directly to `tvna_review.add_photo`, ensuring identical checks (20 MB limit, 1200 px JPG, EXIF stripping, Cloudinary upload, SHA-256 deduplication).
- `MAX_PHOTO_BODY` is set to 30 MB specifically for photo uploads (supporting 20 MB images in base64), while keeping all other API endpoints limited to 64 KB.
- `POST /api/places/<place_id>/photos/<number>/move` reorders photos (photo 1 is the main photo on the website); `POST /api/places/<place_id>/photos/<number>/remove` deletes a photo entry from the place file with a confirmation prompt.
- Handled safely offline with 21 automated tests in `tests/test_stage5d_app.py`.

**Why:** Photos are required before publishing in Stage 6. Integrating photo management into the browser lets reviewers upload photos, set attribution, and verify covers without switching to the terminal CLI.

---

## 2026-11-29: How we join to the team's database later (stage 7), not our own DB

**Decision:** Keep the git-backed JSON files (`data/places/`, one file per place) as the source of truth. We do **not** build our own database. When the website team's database (TvNa-Prototype) is ready, a thin "stage 7" load script reads every place file and **upserts** it into their database, keyed by our `place_id` (e.g. `tvna_p_0001` stored on their row as a `source_ref`). Running it twice changes nothing (the "safe to run twice" rule). Our `place_id` is the join key between our files and their rows.

**Two things to agree with the website team before writing stage 7:**
1. **Field mapping** — their columns vs ours (`place_name`, `aliases`, `area`, `google_maps_url`, `photos`). Agree it first so we don't build the load twice.
2. **Who gives out ids** — while we are file-based we number `tvna_p_NNNN` locally, which is why 5c has the rule "one person at a time, git pull before, push after" (two people would grab the same next number). Once the database owns id assignment, that rule retires.

**Staged plan:** finish the review page on the files (R5, R6) → after the field mapping is agreed, write stage 7 (upsert by `place_id`) → when the database is live, it owns ids and the git-pull rule is dropped.

**Why:** at today's size (a few reviewers, a few hundred clips) git is enough, free, and versioned, and the whole team already uses it. A database adds a server, migrations and auth. Keeping one clean record per place with a stable id makes the later load a small job, so deferring costs us nothing now.

## 2026-11-29: Review page "Match my clips" (stage 5c): place ids decided here

**Decision:**
- The review page gets a "Match my clips" button (screen 1). It runs stage 5c on the "My clips" range (empty range = every clip) and shows the report: matched / new / unclear / unknown id / waiting.
- Place ids (including "use this place's existing id") are decided here, in R4, not on screen 1 (5b). Screen 1 never touches `place_id`.
- Match runs as a **preview first** (`POST /api/match` with `apply: false`): it changes nothing on disk, so the person sees what would happen. "Save matches" (`apply: true`) then writes the place files and the ids into the clips, the same as the command.
- An unclear place is decided on the report: take a suggested existing id, or say "a different place (new)". A "new" place also offers "It's an existing place", which searches the place files by name so the person can pick an existing id by hand. The choice is saved with `POST /api/clips/PP-NNN/places/N/place-id` (`{"version", "place_id": "tvna_p_0001" | "new"}`), which writes that id into the clip — exactly what the command expects on its next run. The page then matches again.
- The range never lowers the chance of a match: 5c always compares each place against **every** place file, whatever the range. The range only chooses which clips get an id this run.
- Only one match runs at a time (a second request gets 409): 5c numbers new places, so two at once would clash. The one-time migration of the old `data/results/places.json` is **never** done from the page (only the command does it), so a run on a practice copy can't move real data.
- Guard rails on the place-id route: only a `verified` place may get an id; a place that already has a real id is refused (edit the clip to change it); an id with no place file is refused; a stale file version is refused (409).

**Why:** matching changes data (new place files, ids in clips), so the person should see a preview and decide the unclear ones before saving. Keeping ids off screen 1 means 5b stays "is this place right?" and 5c stays "which place is it?". The team rule (one person runs 5c at a time, git pull before, push after) is unchanged; the page shows it.

## 2026-11-29: Match page is a to-do list, one place at a time (replaces the batch preview/apply)

**Decision:**
- The Match page (`review/match.html` + `match.js`) is now its own page (step 2 of 4, see the pages plan) and a **to-do list**: it lists only `verified` places that still have no `place_id`. A place with a `place_id` (an existing id or `"new"`) is done and leaves the list.
- The person opens **one** place at a time. The page searches the place files by the place's names/Maps link (`GET /api/places`) and shows the possible same places. The person clicks **"Same place: use tvna_p_XXXX"** or **"New place"**; the choice is saved for that one clip with `POST /api/clips/PP-NNN/places/N/place-id`, then that place leaves the list and the next one opens.
- This replaces the batch flow (range → `POST /api/match` preview → "Save matches" → grouped report). `POST /api/match` and `match_clips()` (the command's engine) stay for the command line; the page no longer calls `/api/match`.
- `/api/clips` now returns `place_id` for each place (it did not before), so the page can tell a matched place from one still to do. This is the only server change; the place-id route and its guard rails (verified-only, no overwrite, 409 on stale) are unchanged.
- Empty list → "all matched"; the "Next: Publish" button appears only once the Publish page exists (`nextStepLink` returns null until then).

**Why:** the team wanted each review step to be a plain to-do list where finished items disappear, and matching one place at a time (see the suggestions, click once) is simpler than reading a five-group batch report and deciding "apply all". The safety is the same because every save still goes through the same place-id route; only the screen changed.

## 2026-11-28: Review page screen 1 (Clean, 5b): what it saves and how it searches

**Decision:**
- The form changes only `place_name`, `place_name_alt`, `area`, `google_maps_url`, `cleaner_note`, `cleaned_by` and the status. It sends only the fields the person changed, and empty boxes become `null`.
- "Your name" is a fixed list (`tvna_review.REVIEWERS`: Titi, Rak, Reach), plus the name already in `cleaned_by` if it isn't on the list.
- The "same place?" box (`GET /api/places`) compares names the way 5c does. It shows a place file when the score is 70 or more (5c's "unclear" starts at 75), when one name contains the other (3+ letters), or when the Maps link is exactly the same. It never opens a short link, so it makes no network call.
- The transcript is cut into sentences with stage 4's own `split_transcript`, so the highlighted sentences are the ones Gemini saw.

**Why:** a person decides, so the box shows a bit more than 5c would match. A fixed name list avoids spelling mistakes in `cleaned_by`. Reusing stage 4's split keeps `segment_ids` pointing at the right sentences.

## 2026-11-28: The review page runs only on this computer

**Decision:** `review_app.py` uses Python's own `http.server` and listens on 127.0.0.1 only.

- It refuses any request whose `Host` or `Origin` is not this page, and any POST that isn't JSON.
- Saves go through `tvna_review.save_review`.
- A file changed since it was opened gets HTTP 409. A clip that can't be reviewed (broken file, stage 4 not run) gets 422.
- The log holds only the method, the route and the code.

**Why:** other websites open in the same browser must not be able to read or change the clips, and the Cloudinary key never leaves the server.

## 2026-11-28: Each person cleans, matches and photographs their own range of clips

**Decision:** the team splits the clips in ranges of whole tens (e.g. A: `PP-001`–`PP-039`, B: `PP-040`–`PP-079`). Each person reviews (5b) and matches (5c) only their range, so a shell pattern picks it (`data/clips/PP-0[4-7]?.json`). 5c still runs one person at a time. Each person photographs (5d) the new places from their own 5c report; older places with no photo are shared out in the team chat. One person runs stage 6 after everyone has pushed.

**Why:** two people never edit the same clip file, and the photo work follows the 5c report, so nobody photographs a place twice.

**Other options:** 5c on all clips each time (rejected: it writes into other people's clips and shows them their unclear places).

---

## 2026-11-28: Stage 6 publishes photos and video links; no photo, not published

**Decision:**
- Each record in `final_dataset.json` gets `photos: [{url, source, credit}]` from its place file (`sha256` stays in the pipeline). Each mention gets `video_url` (the TikTok link) and `cover_url` (from stage 2, or `null`).
- A verified place with no photo yet is left out, with a warning giving the 5d command. A place with a mistake in its photo list is left out too, pointing to `stage5d_check_photos.py`.

**Why:** the website needs at least one picture per place; leaving a place out is safer than showing an empty card, and the warning says what to do.

**Limit:** Beans Barley (`tvna_p_0001`) drops off the website until it gets a photo.

**Note for the website team:** new fields `photos`, `mentions[].video_url`, `mentions[].cover_url`.

---

## 2026-11-28: Photos belong to the place (stage 5d), on Cloudinary

**Decision:**
- Photos are added after 5c, only to **new** places (0 photos); a known place already has them. 1 to 5 per place, photo 1 is the main one.
- `stage5d_add_photo.py` (and later the review page) uses one shared function, `tvna_review.add_photo`. Each photo is checked (20 MB at most, 5 at most, not the same picture twice), made a 1200 px JPG without EXIF (no GPS), and put on Cloudinary as `tvna/places/<place_id>-<first 10 of sha256>`. Only the link goes in the place file.
- Each entry is `{url, source, credit, sha256}`. `source` is one of a fixed list; `credit` is needed.
- Removing a photo takes it off the place file only; the picture stays on Cloudinary.
- Photos stay in our place files for now. A later step loads them into the website team's database, once the field differences are agreed.

**Why:** the photos show the place, not one video, so they go in the place file. A fixed public_id per picture means a retry replaces the upload instead of making a copy.

**Risk (the user's choice):** Google Maps photos belong to whoever posted them, and Google's terms don't allow re-hosting them. Every photo keeps `source` and `credit`, so these can be found and swapped later.

**Other options:** photos per clip (rejected: the same place would show different photos per video); store the pictures in git (rejected: the repo would grow fast).

---

## 2026-11-28: One file per place; ids stay numbers until the database

**Decision:**
- One file per place, `data/places/<place_id>.json` (place_id, place_name, aliases, area, google_maps_url, photos). The first 5c run moves the old `data/results/places.json` into these files and deletes it, unless it holds a name, district or link a place file lacks. Stage 6 reads the folder.
- New ids stay counted numbers (`tvna_p_0002`, ...). For a short time ids were made from the Google Maps link, so two computers would not clash; the user dropped that because a database will hand out the ids next.
- Until then, one person runs 5c at a time: `git pull` before, push after.

**Why:** the database is the next step and will give out ids safely; until then, numbered ids are simpler to read.

**Limit:** two people running 5c at once would give the same number to two shops.

---

## 2026-11-27: Fixes from a full review of every stage

**Decision:**

- Stage 4 never drops location words. When a long video is read in parts, every part's `area_description` and its other districts are kept ("also: …"). A word counts as already there only as a whole word ("street 5" is not in "street 51").
- 5c fixes a place's district in `places.json` even when nothing else is new: a Khmer name becomes the English name from `areas.json`, extra spaces go, an old list becomes text. A different district from a clip is reported on every run (so stage 6's warning always has an explanation); "website name stays" is said only once.
- Stage 6 publishes a number typed by hand as text (`5` → `"5"`) with a warning, instead of losing it. 5b lists it as a problem, so the team fixes it first.
- Stages 3 and 4 wait and retry only when Gemini is busy, the connection drops or the answer comes cut off. Any other error (a bug, a certificate problem) stops at once with the real cause, instead of 80 s of retries and "Gemini is busy".

**Why:** a review found each of these could lose data or hide a problem without any message.

## 2026-11-18: Different names for one place: the team links them now, Gemini hints in Capstone 2

**Decision:** when creators call one place by different names, the team links them in 5b: the Maps link of the right place (5c matches by link first), a search of `places.json`, every other name in `place_name_alt`, and a decision on every unclear match after 5c. Giving Gemini the known names as hints (with saving the team's fixes and a test score) moves to Capstone 2.

**Why:** 5c already matches different names through the Maps link, the aliases and close spellings, and asks a person when unsure. The hints need many reviewed clips to learn from and to score; only two clips (one café) are verified so far.

**Other options:** build the hints now (rejected: too few reviewed clips to know if it helps).

## 2026-11-18: One district per place, as text, in every file

**Decision:** `area` is one district as text (e.g. `"Chamkar Mon"`), or `null`, never a list, in clip files, `places.json` and `final_dataset.json`.

- Stage 4: if Gemini names more than one district, the first goes in `area` and the others in `area_description` ("also: …"), so nothing is lost. The same happens when a long video's later part names another district. The Gemini prompt is unchanged (still v5).
- 5b: a list is a problem ("write one district as text").
- 5c: a new place takes the clip's district; an empty one is filled later; a different one is only reported (`another district "…", places.json keeps "…"`). An old `places.json` with a list is read and saved back as text, and the report names any district left out. A hand-typed `area` that is not a district (e.g. "BKK1") is kept until a clip brings a real district; the report then says what it replaced.
- Stage 6: the district in `places.json`, else the first one from the clips; other districts give a warning.
- `data/gemini_answers/` keeps its old shape (never edited).

(Earlier the same day only `final_dataset.json` had changed, and clips accepted both shapes. The user asked for text everywhere.)

**Why:** for now the website shows one district per place. Branches (one place, many branches, each with its own district and Maps link) are planned for Capstone 2.

**Other options:** keep the list (rejected: the website wants one value for now); pick the district named by the most clips (rejected: harder to explain; the first one matches how 5c keeps the first Maps link).

**Note for the website team:** `area` in `data/results/final_dataset.json` is now text or `null`, not a list.

## 2026-11-18: data/ is grouped by what the files are

**Decision:** `areas.json` moved to `data/reference/` (fixed lists, set once). `places.json` and `final_dataset.json` moved to `data/results/` (made by stages 5c and 6). `clips/`, `audio/` and `gemini_answers/` stay as they are.

**Why:** the files sat loose in `data/` next to the folders, so it was hard to see which ones are inputs and which ones the scripts make.

**Note for the website team:** read `data/results/final_dataset.json` (was `data/final_dataset.json`).

## 2026-11-18: A checker for the team review (5b)

**Decision:** `stage5b_validate_clips.py` checks the team's hand edits before stage 5c. It only reads the clip files and never changes them. It lists each place as a problem, to review, or ready, and exits with an error when there is a problem.

**Why:** the first real review (PP-005) had 4 easy mistakes: `"verfied"`, `"7 Makara"`, `"nothing"` instead of `null`, and an edited `missing_fields`. Nothing warned about them until 5c and 6, and the typo alone kept the place off the website without any error.

**Other options:** let 5c refuse such files (rejected: 5c writes files, and a check that changes nothing is safer to run any time); fix mistakes automatically (rejected: a person should see and fix their own edits).

## 2026-11-18: A place not found on Google Maps is held back

**Decision:** if the team can't find a place on Google Maps (so no district and no Maps link), they leave `area` and `google_maps_url` as `null`, write what they tried in `cleaner_note`, and keep `verification_status: "needs_review"`. It is not published and not rejected.

**Why:** the website filters places by district, so a place with no district would be hard to find; and a place nobody could confirm may not exist. Holding it back loses nothing: someone can try again later.

**Other options:** publish without a district (rejected: unconfirmed, and missing from district filters); reject (rejected: the place may be real, just hard to find).

## 2026-11-18: Duplicates are removed in stage 1, before any tokens are spent

**Decision:** stage 1 takes a list of links (`--from-file links.txt`, with `--check-only` to look first). It turns every link into its TikTok video number and compares it with every clip in `data/clips/` and `duplicates/`, and with the links above it. Only new videos get a clip file. The video number is also saved as `source.video_id`. Stage 5a stays as a safety net (e.g. a clip file copied by hand).

**Why:** before, a duplicate could go through stages 2–4 (TikTok download, two Gemini calls) and only then be moved by 5a. That wastes tokens.

**Storage:** no database. The clip JSON files in git are the data; `git pull` first so stage 1 sees the team's clips. A database is worth it only with many thousands of clips or many people adding links at the same time.

**Other options:** check duplicates only in 5a (rejected: tokens already spent); a separate "clean the list" script (rejected: one more command to remember; stage 1 already reads every clip).

## 2026-11-17: Only verified places get a place_id and reach the website

**Decision:** stage 5c matches or creates a place only when the team set `"verification_status": "verified"` in 5b. Every other status (`needs_review`, `auto_added`, empty, a typo) is listed as "waiting for review", and nothing changes for it. Stage 6 also publishes only `verified` places; one with a `place_id` that isn't verified is left out with a warning.

**Why:** 5c names a new place after its clip, and that name goes to the website. Before this, 5c also created places from unchecked clips, so a name Gemini got wrong could become the website name.

**Other options:** let stage 6 warn about unchecked names but still publish them (rejected: the wrong name would still be shown).

## 2026-11-17: Stage 4 uses the TikTok caption (prompt v5)

**Decision:** stage 4 reads the transcript and the caption.

- `place_name` = the English name if one is said or written, otherwise the Khmer name. When the caption writes that name, the caption's spelling is used. (Real runs: a first draft of v5 kept PP-002's spoken "Hanjang Coffee & Eatery" as the name when the caption wrote the shorter "Hanjan Coffee". After adding `name_source` (Gemini says where the name came from), the caption's "Hanjan Coffee" became the name and the spoken one went to `place_name_alt`.)
- `place_name_alt` = every other name said or written, including the misheard spelling (e.g. "ALWAYS selfie booth" when the caption says "Luv selfie booth").
- A place named only in the caption counts. It gets the flag `name_from_caption`. A place the transcript doesn't back up is never `auto_added`.
- A "name" that is only @accounts or #hashtags is kept but `rejected` (flag `name_is_tag`). The prompt's example is made up (not one of our clips), so it can't help a clip score well later.
- A `[no speech]` clip with a caption is read from its caption.
- Stage 4 refuses a clip whose caption hasn't been read yet (missing or `""`), so the caption is never skipped by accident.

**Why:** speech-to-text mishears names; the creator types the caption, so its spelling is usually right. Keeping every other name means nothing is lost, and the team picks the final name in 5b.

**Other options:** let stage 3 spell names from the caption (see the next decision); use only the transcript (keeps misheard names).

## 2026-11-17: Stage 3 stays audio only

**Decision:** stage 3 does not get the caption. (Plan step B was built, then undone.)

**Why:** with the caption, stage 3 wrote the caption's spelling, so the heard spelling disappeared from the transcript. Stage 4 then couldn't keep it in `place_name_alt`.

**Lesson:** every plan now follows one real clip through all stages (in "Coming next", Capstone 2).

## 2026-11-17: One name on the website

**Decision:** `final_dataset.json` gets one `place_name` per place, with no `place_name_alt` (plan step D, done). Other names stay as `aliases` in `places.json`, for matching future clips.

**Names compared:** the clip's `place_name` and every `place_name_alt` are compared with each place's `place_name` and every `aliases` entry in places.json.

- The published name is `place_name` in places.json. Stage 5c sets it from the clip that creates the place, so the team picks the right name in 5b before 5c. To change it later, edit places.json; the old name is already in `aliases`.
- An empty name is published as `null` with a warning. Stage 6 never takes an alias instead, because an alias may be a misheard name.
- When a clip calls a known place something else, 5c says once which name the website keeps (`website name stays "…"`). A stage 6 warning on every run was tried first, but it fired for every correct Khmer name or other spelling, so it was dropped.
- 5c creates places only from `verified` clips (decision above), so the name the team approved is the one published.

**Why:** a misheard name like "ALWAYS selfie booth" helps matching but must not be shown to visitors.

**Note for the website team:** the `place_name_alt` field is gone from `final_dataset.json`.

## 2026-11-17: Caption now, counts later

**Decision:** stage 2 saves only the caption for now. View, like, comment and share counts are for Capstone 2.

## 2026-11-17: Checks before every push

**Decision:**

- Every "skip if already done" check is tested with filled, `null`, `""` and a missing key. Running twice must change nothing and make no TikTok or Gemini call.
- `python tests/run_all.py` must pass.
- A code review runs on the changes. The report says what it found and what was fixed.

**Why:** a stage 2 bug (a saved `null` caption asked TikTok again on every run) got past tests that only used filled values.

## 2026-12-01: No minimum photo size

**Decision:** the 600 px minimum on each side is removed from photo checks. Other checks stay (20 MB, 5 per place, no duplicates, 1200 px JPG without EXIF).

**Why:** the team could not find large photos on Google Maps, and the check blocked every small one. A small photo may look blurry on the site.

## 2026-12-04: A clip stays open through all review steps

**Decision:** after each step the review page shows the same clip's next step (Clean → Match → Photo → Publish). It moves to the next clip only after Publish, or when every place of the clip is rejected.

**Why:** jumping to a new clip after Clean hid the Match step of the clip just cleaned.

## 2026-12-04: Publish preview and editing a published clip

**Decision:** the Publish step first shows a read-only card per place (photo, name, district, Maps link, category, price, hours, menu, opinion, build warnings), built by the same join as stage 6 (`build_records` in `stage6_build_final_dataset.py`). **Edit** sends a place back to Clean (`needs_review`). A published clip can be edited in place (Show done on) with one **Save and publish** button: it saves only the changed fields, then rebuilds the dataset. A saved edit of a verified place with a real `place_id` also copies `place_name`, `google_maps_url` and `area` onto the place record (`tvna_review.sync_place`), keeping the old name in `aliases`. A failed rebuild shows "Saved, but the website was not rebuilt" with Retry; the edit is never lost.

**Why:** the team could not see what the website would get before building, and fixing a published name or district meant editing the place file by hand.

## 2026-12-04: Clip category is a list; sub_category removed

**Decision:** a clip place's `category` is a list of values from the fixed category list (Gemini picks, best match first). Nothing fits = `null`. An old single text is read as a list of one. `sub_category` is removed everywhere. In the dev database `clip_fields.category` becomes `text[]` (migration `004_category_list.sql`). `data/gemini_answers/` is not edited.

**Why:** a place can be both a cafe and a bar, and the final dataset already holds a list. `sub_category` was free text nobody used.

## 2026-12-04: final_dataset moves into the dev DB (planned)

**Decision:** the published dataset gets its own table `tvna.final_dataset` in the dev DB (same columns as `docs/database-plan.md`). Stage 6 writes it in one transaction (upsert, then delete places no longer published). The review app reads "published" from the table, and the website reads the same table. `final_dataset.json` stays only as an optional export. A separate prod DB with `stage7_publish_prod.py` comes later, with the same table shape. Steps: 1 migration (done), 2 stage 6 (done 2026-12-05, see below), 3 review app, 4 web query.

**Why:** the file is local, so one laptop showed clips as published and another did not (see `bug.md`). Stage 6 already builds every record from data in the DB.

## 2026-12-05: Stage 6 writes tvna.final_dataset (step 2)

**Decision:** a stage 6 run with no clip ids writes the built records to `tvna.final_dataset` in one transaction (`FinalDatasetStore.replace` in `db/store.py`): add new places, update changed ones, delete places no longer built. A run with clip ids is partial (wrong popularity and mentions, and the delete would wipe other places), so it writes only the JSON file. The DB is written first, then the file; a database error leaves both untouched, and "every verified place has no photo" still stops before either. "Unchanged" is decided in Python (`plan_changes`): the stored row is read in the same transaction and compared by value with the new row (`final_row`); only new or different rows are upserted, and only they get `published_at = now()`. `""` or a missing key is null, a missing list is `[]`. In the table a mention is slim (`clip_id`, `speaker_opinion`); the website reads creator, video link and cover from `tvna.clips`. `final_dataset.json` is unchanged (full mentions).

**Why:** the compare in Python is testable offline and gives exact counts; SQL `IS DISTINCT FROM` would not be tested until a real run. Slim mentions follow `docs/database-plan.md` (no data twice). The review app's Publish runs stage 6 with no ids, so it now fills the table too. Not yet run on the dev DB.

## 2026-12-06: Google link rule: only full Maps links with a place code
- A verified place's `google_maps_url` must carry its place code (`!1s0x…:0x…`, `ftid=` or `cid=`) in the text: the full link from the browser address bar. A short Share link (`maps.app.goo.gl`) is rejected by `check_place`, so it can't be verified. The review page warns when it is pasted.
- Why: the Share link changes every time and hides the code behind a redirect. Comparing the code is the one reliable "same place?" test; names differ between videos.
- The Match page search compares the code and never opens a link (no internet). Stage 5c's `maps_key` still follows short links for old data.
- Old places with short links now show a problem until someone pastes the full link.

## 2026-12-09: Publish only the clips the team picks
- **Bug:** a cleaner finished some clips, clicked Publish, and every ready clip went to the website (Publish ran stage 6 with no ids = whole DB).
- **Decision:** `stage6 PP-id ...` (and `POST /api/publish {"clips": [...]}`, now required) publishes **only those clips**. The Publish button and "Save and publish" send the open clip only. Before, clip ids made a preview that wrote nothing.
- A named clip adds its mention; other ready clips on the same place do not. Clips already on the place's row are read again so popularity and old mentions stay right. Only the named clips' places are written. Same 8-team-fields rule as before.
- **Never deletes:** un-publishing (lost photo or `verified`) still happens only in the full run (no ids), run by hand.
- No data shape change. `FinalDatasetStore.replace(records, prune=True)`: per-clip publish passes `prune=False`.

## 2026-12-09: Photo credit is optional
- A photo's `credit` may be `null` (empty box in the Photos window, no `--credit` in stage 5d). Source is still required.
- Why: the team often can't tell who posted a photo. The database column and the final_dataset template already allowed `null`, so no data shape change.
- Removed: the credit check in the Photos window, `add_photo`, the web API and `photo_problems` (so an empty credit no longer blocks publishing).

## 2026-12-09: Fewer database round trips in the review page
- **Why:** the dev database is remote (about 0.3 s per query). A click made 15–20 queries one after another (a save took about 8 s).
- **Reads:** `DbStore` and `PlaceStore` read a clip or place with its fields, aliases and photos in one query (JSON inside the row), not 2–3. Same data back (checked against the old code on the real DB).
- **Writes:** a clip or place save sends its statements in one pipeline inside the transaction.
- **Cache:** the review page keeps the places list and the published rows for 30 s (`CACHE_SECONDS`). Any save through the page clears it first. A teammate's change (or a command run in a terminal) can show up up to 30 s late in the clip list and the Match search. Match, save and publish never use the cache.
- No data shape change. Not changed yet: Publish still starts its own process; the page still reloads the clip list after a save.

## 2026-12-10: The clip list skips the transcript
- `DbStore.all_small()` (used by `GET /api/clips`) reads clips without `stt_settings`, `stt_transcript` and `ground_truth` (set to null). The list never shows them; opening a clip, Match, Publish and the stages still read the whole clip.
- Why: those columns are the biggest part of what the remote database sends. On the real DB the list read took about half the time (e.g. 4.7 s → 2.1 s on a slow network moment). The list output was identical to the old one (72 clips).

## 2026-12-10: Reads load only what the page or stage 6 uses
- **Clip list** (`all_small`): also leaves out each place's `confidence`, `missing_reasons`, `segment_ids` and `evidence_text`. The user agreed that a place whose `evidence_text` is a placeholder such as "N/A" is no longer flagged in the list (stage 5b still flags it).
- **Stage 6 and the Preview** (`all_for_build`, `get_for_build`): per clip only the creator, video and cover links; per place only id, name, status, opinion and the 6 list fields. Same records and warnings as before (checked on the real DB: 40 records).
- **Published mentions:** the database sends only the clip ids (`jsonb_path_query_array`), not the whole mentions JSON.
- **Rule:** a clip read with fewer columns is a `PartialClip`; `write_clip` refuses to save it (it would write null over the transcript). Saves, opening a clip and Match apply still read the whole clip. Making those partial is a separate step, not approved yet.

## 2026-12-10: A review save writes only the changed place columns
- **Why:** every save read the whole clip (transcript, links) and rewrote the clip and all its place rows.
- **Save:** `DbStore.get_for_edit` reads only the clip id, `duplicate_of`, the extraction and all place columns (a `PartialClip`). `DbStore.save_fields(clip_id, {position: {column: value}})` updates only the changed columns, in one pipeline; the `clips` row is not touched. `write_clip` stays for stages 1–4.
- **Version:** `clip_version` now hashes only the clip id and its places, so a light read and a full read give the same one. Browser tabs opened before this change get one "changed" refusal on their first save; reload the page.
- **Not covered by the version any more:** clip-level `notes`, `source`, `stt`. The page never edits them.
- **Checked on the real DB (rolled back):** same stored clip as the old save; the light read took 0.3 s against 1.3 s for the full read. The write itself was already one round trip, so the save gain is mostly the read. `cursor.rowcount` is -1 inside a pipeline, so a save to a missing place row is not detected there (the version check and the clip lock cover it).
- **Done so far:** the review save, Match apply (page and stage 5c command), place-id, new place, and opening a clip (step B, 2026-12-10).
- **Step B, Match:** `match_clips` records `{clip_id: {position: {"place_id": id}}}`; `write_all(places, entries, clip_changes)` writes the places, then those place_ids with `write_field_changes`, in one plain transaction (not a pipeline). Both callers read with `get_for_edit` / `all_for_edit` (Match only reads ids, names, status and the place columns). `write_clip` refuses a `PartialClip`, so a light clip can never be saved whole.
- **Step B, Open clip:** `DbStore.get_for_view` leaves out `stt_settings`, `ground_truth` and the cover link (null); transcript, caption and video link stay. `clip_of` uses it (open, preview, Publish check); the three save routes call it with `for_save=True` (the edit read). `set_place_id` now reads the clip once.
- **Unchanged:** `sync_place` keeps the full `PlaceStore.get` (`write_place` deletes and rewrites photos and aliases).
- **Checked on the real DB (rolled back):** Match apply stored the same clip as the old whole-clip write, with only that place_id changed; reading every clip for Match took 1.4 s against 7.1 s.
- No data shape change.
