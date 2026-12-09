# TvNa

<p align="center">
  <strong>TvNa</strong> is a platform designed to help you discover new hangout spots and food places in your area. Whether you’re looking for a cozy café, a trendy restaurant, or a fun place to chill with friends, <strong>TvNa</strong> makes it easy to find the perfect spot.<br/>
  But <strong>TvNa</strong> is more than just a discovery tool — it’s also a community. Users can share their experiences, post about hidden gems, and recommend places that others may have never known about. Explore, share, and connect with fellow foodies and adventurers on <strong>TvNa</strong>!
</p>

---

## Data pipeline

Turns **TikTok videos about places in Phnom Penh** into the `tvna.final_dataset` table in the dev database: one record per place, for the TvNa website.

**Scope:** TikTok videos only. Places in Phnom Penh only.

> **2026-12-03 — clips are moving to the dev database, one stage at a time.** Stages 1–4, the 5b check, 5c, 5d and 6 now use the dev DB (clip ids; photos are saved on the place there; stage 6 writes `tvna.final_dataset`, no file since 2026-12-08); the review page reads and saves in the dev DB too (step 10). Stage 5a (dedupe) was removed: stage 1 already refuses a video that is in the DB. The real check of 1–4 passed on 2026-12-03; the review page has not had a real write run yet. See `docs/plan-stage-db.md`.

**Contents:** [Words you'll see](#words-youll-see) · [The pipeline in one picture](#the-pipeline-in-one-picture) · [How a clip file grows](#how-a-clip-file-grows) · [The status of a place](#the-status-of-a-place) · [The 5 JSON files](#the-5-json-files-templates) · [How `place_id` works](#how-place_id-works) · [Where we are now](#where-we-are-now) · [Setup](#setup-once-per-computer) · [How to run](#how-to-run) · [Test stages 1–6 yourself](#test-stages-16-yourself) · [Stages 1–6](#stage-1-add-videos) · [Team review (5b)](#stage-5b-team-review) · [Photos (5d)](#stage-5d-photos-for-new-places) · [The team's flow](#the-teams-flow) · [Team rules](#team-rules)

---

## Words you'll see

| Word | Meaning |
|---|---|
| **clip** | one TikTok video |
| **clip** | one TikTok video. From stage 1 it is a row in the dev database (`tvna.clips`, with its places in `tvna.clip_fields`) |
| **clip file** | the old JSON file for one clip, e.g. `data/clips/PP-002.json`; stages 2–4 still read it until they move to the DB |
| **place** | a shop, café or other spot in a video. One video can show several places |
| **place record** | one place inside a clip file (the `fields` list has one record per place) |
| **place file** | one file per **real** place, `data/places/tvna_p_0001.json`: its website name, other names, district, Maps link and photos |
| **photo** | a picture of a place (1–5 per place), on Cloudinary; the place file keeps its link, source, credit and fingerprint (`sha256`) |
| **cover** | the TikTok video's own cover picture, shown next to the creator's mention |
| **status** | `verification_status` of a place: `rejected`, `needs_review`, `auto_added` or `verified` ([see below](#the-status-of-a-place)) |
| **`place_id`** | the ID of a real place, e.g. `tvna_p_0001`. Two videos about the same café get the same one |
| **caption** | the text the creator typed under the TikTok video |
| **transcript** | the words spoken in the video, written down by Gemini |
| **district** | one of Phnom Penh's 14 districts, from `data/reference/areas.json` |

---

## The pipeline in one picture

```
 TikTok links ─► 1 Collect ─► 2 Audio ─► 3 Transcript ─► 4 Places ─► 5b Team review ─► 5c Match ─► 5d Photos ─► 6 Final dataset
 (links.txt)    (duplicates   (TikTok)   (Gemini)        (Gemini)    (people)          (data/places/) (people,    (website file)
                 removed here)                                                                        new places)
```

Each video is **one clip**. Stage 1 saves it in the dev database; every stage fills its own part, prints what it did and the next command, then stops so you can check.

| Stage | Who | Reads | Writes |
|---|---|---|---|
| **1. Collect** | script | TikTok link(s) | a new **clip** in the dev database (`tvna.clips` + `tvna.clip_fields`) with `clip_id` and `source` (link, video id, creator, date). A video we already have gets **no** clip |
| **2. Audio** | script (TikTok, Cloudinary) | `source.url` | `data/audio/PP-NNN.wav`; in the clip: `audio_file`, `source.caption`, `source.cover_url`, `source.posted_at` |
| **3. Transcript** | Gemini | the WAV | in the clip: `stt` (the transcript, Khmer + English) |
| **4. Places** | Gemini + code | `stt.transcript` + `source.caption` | in the clip: `fields` (one object per place) and `extraction`; a copy in `data/gemini_answers/PP-NNN.json` |
| **5b. Team review** | **people** | places that are not `verified` yet | fills what is missing, then sets `verification_status` to `verified` or `rejected` |
| **5c. Match** | script | `verified` places | `fields[].place_id` in the clip; one row per real place in the dev DB |
| **5d. Photos** | **people** + script (Cloudinary) | new places (0 photos) | 1–5 photos in the place file: `photos: [{url, source, credit, sha256}]` |
| **6. Final dataset** | script | clips + `data/places/` + `areas.json` | `tvna.final_dataset` table (only `verified` places with at least 1 photo; with photos, video links and covers) |

Stages 2, 3 and 4 cost time and Gemini tokens, so duplicates are stopped **before** them, in stage 1.

---

## How a clip file grows

> Stage 1 now saves these values in the dev database. The JSON shape below is what stages 1–4 now keep in the database; the database stores the same shape. Stages 5c–6 still read it from `data/clips/`.

One real clip, PP-002. Each stage adds these parts (everything else stays `null`):

| After stage | New in the clip file |
|---|---|
| 1 | `clip_id: "PP-002"`, `source.url`, `source.video_id`, `source.platform`, `source.creator`, `source.collected_at` |
| 2 | `audio_file`, `source.caption` ("…dope Tteobokki… 🛵Hanjan Coffee"), `source.cover_url` (the video's cover picture on Cloudinary), `source.posted_at` |
| 3 | `stt.transcript` (30 lines), `stt.model` |
| 4 | `extraction` (model, `prompt_version: "v5"`) and `fields`: one place, below |
| 5b | the team fills `area`, `google_maps_url`, `cleaned_by`, sets `verification_status: "verified"` |
| 5c | `fields[0].place_id` (after the review; PP-002 is still waiting for it) |

The place in `fields` right after stage 4 (real values, some fields left out). **This is what the team reviews:**

```json
{
  "place_name": "Hanjan Coffee",
  "place_name_alt": ["Hanjang Coffee & Eatery"],
  "area": null,
  "area_description": "Toul Tompoung area",
  "google_maps_url": null,
  "completeness": 0.67,
  "missing_fields": ["area"],
  "verification_status": "needs_review",
  "flags": ["name_from_caption"],
  "cleaned_by": null,
  "cleaner_note": null
}
```

Read it like this: `missing_fields` says the **district** is missing; `flags` says the name **comes from the caption** (check it); `google_maps_url` is always empty after stage 4 (the team finds it). `category` is a list from the fixed category list (Gemini picks, best match first; none = `null`). [Stage 5b](#stage-5b-team-review) explains every one.

---

## The status of a place

Every place record has a status (`verification_status`). It decides what happens next.

| Status | Set by | Means | On the website? |
|---|---|---|---|
| `rejected` | stage 4 or a person | not a real place: no name, only a #hashtag or @account, or a person decided it's wrong or outside Phnom Penh | **no**, never |
| `needs_review` | stage 4 | found, but something is missing or uncertain | **no**, waits for a person |
| `auto_added` | stage 4 | found, with all 3 key fields (name, district, opinion) | **no**, waits for a person |
| `verified` | **a person** (5b) | checked and approved | **yes**, after 5c gives it a `place_id` and 5d at least 1 photo |

**`auto_added` does not add the place anywhere.** It is only a label meaning "this place looks complete". The place stays in its clip file like every other place, and a person must still check it and set `verified`, exactly like `needs_review`. The reviewer just has less to fill in. (The name comes from an old plan to publish complete places without review. That plan was dropped.)

```
stage 4:     rejected        needs_review        auto_added
                                   └────────┬─────────┘
stage 5b:          a person checks it:   verified   or   rejected
                   (not found on Google Maps: stays needs_review, held back)
stage 5c, 6:       only verified places get a place_id and go on the website (with at least 1 photo, 5d)
```

---

## The 5 JSON files (templates)

Each file type has an empty template in `templates/`. You never copy them by hand; the scripts do.

| Template | Becomes | Made by | Then used by |
|---|---|---|---|
| `tvna_clip_template.json` | one clip per video: a dev-DB row (`tvna.clips` + `tvna.clip_fields`) | stage 1 fills it from the template | stages 2, 3, 4 fill it; 5b people fix it; 5c adds `place_id`; 6 reads it |
| `tvna_clip_place_template.json` | one object in a clip's `fields` list (one per place in the video) | stage 4 | 5b, 5c, 6 |
| `tvna_places_template.json` | one file per **real** place, `data/places/<place_id>.json` (names, district, Maps link, `photos`) | stage 5c | stage 6 (the website name) |
| `tvna_areas_template.json` | `data/reference/areas.json`: the 14 districts (fixed, nobody runs it) | the team, once | stages 4, 5c, 6 check districts against it |
| `tvna_final_dataset_template.json` | a `tvna.final_dataset` row: one record per place, for the website | stage 6 | the website |

```
clip file (one per video) ──5c──► place file (one per real place) ──6──► tvna.final_dataset (website)
   fields[] = places in it            all names of the place                one record per place
                                          ▲
                              areas.json (districts) is checked by 4, 5c, 6
```

---

## How `place_id` works

A **clip** is one video. A **place** is one real shop. Many videos can show the same shop, sometimes spelled differently. `place_id` says "these are the same shop", so the website shows it **once**, with every video under it.

```
PP-005.json  "Beans Barley", also "Beans Bali"        (@motokhiev.bydm) ─┐
                                                                          ├─► tvna_p_0001 ─► one row in tvna.final_dataset
PP-007.json  "Beans Barley", also "Beans and Barley"  (@pengpos)        ─┘                  popularity = 2 creators
```

(Real data: two creators, one café, the same Maps link. Its place file keeps all three names in `aliases`.)

**Where it lives:** the same `place_id` is written in 3 files:
- the clip: `fields[].place_id` (which shop is this place?)
- its place file, `data/places/<place_id>.json`: the shop itself: website name, all other names (`aliases`), district, Maps link, photos
- `tvna.final_dataset`: one record per `place_id`

**Who sets it:** only stage 5c, and only for `verified` places. Gemini never does. You type one only when 5c asks (below).

**Before matching:** only `verified` places are matched. `rejected` places are skipped. A place that already has a `place_id` only adds what is new (another name, a district or Maps link the place didn't have) and a note when its district differs; every other status is listed as "waiting for review" and nothing changes. A `place_id` written by the team that has no place file is reported as `unknown_id`.

**Names compared:** the clip's `place_name` and every `place_name_alt` are compared with each place's `place_name` and every `aliases` entry in the place files. Before comparing, names are cleaned: capitals, spaces, punctuation and accents don't matter, `&` = `and`, `ឲ` = `ឱ`.

**How 5c decides** (each `verified` place, in order; the first check that fits wins):

| # | Check | Result |
|---|---|---|
| 1 | Same Google Maps link as **one** place (compared by its place code; a verified place always has a full link, see the Google link rule in the field guide) | same place |
| 1b | Same Maps link as **two or more** places | **unclear** |
| 2 | Same name as **one** place (name or alias) | same place |
| 2b | Same name as **two or more** places | **unclear** ("candidates …") |
| 2c | Same name, but a **different** Maps link | **unclear**: "another branch, or a different place?" |
| 3 | Name 95% or more alike with exactly one place (not for Khmer names) | same place; the new spelling is added to `aliases` |
| 4 | 75–94% alike, one name inside the other (3+ letters), or a close Khmer name | **unclear**: `place_id` stays `null`; 5c suggests up to 3 places |
| 5 | Anything else | **new** place, named after this clip's `place_name`, with the next number (`tvna_p_0002`, `tvna_p_0003`…) |

**New ids are numbers:** the next free one after the highest (`tvna_p_0001` → `tvna_p_0002`). Two computers running 5c at once would both pick the same number, so **one person runs 5c at a time** until the database gives out the ids.

**Places are rows in the dev DB.** 5c saves the places and the clips in one step, so a clip never points to a missing place. The old `places.json` is archived, not imported.

**Team rule, so 5c runs never clash:**
1. **One person at a time** runs 5c. Say in the team chat before you start.
2. No `git pull` or `git push` for 5c: the database is shared.

Every name that gets a `place_id` is added to that place's `aliases`, so next time it matches exactly. That's why "Beans Bali" (PP-005's other name) and "Beans and Barley" (PP-007's) are both in `aliases` now: a future video with either spelling matches at once.

**What you do:**
- **Unclear:** write the suggested id in the clip's `place_id` if it's the same shop, or `"new"` if it's a different one. Run 5c again.
- **Wrong match** (two different shops got one id): in the clip, write `"new"` (or the right id) in `place_id`, **and** in the old place's file (`data/places/<place_id>.json`) remove the wrong name from `aliases`. If you skip the second part, the next video with that name comes out "unclear" (checked: `candidates tvna_p_0001, tvna_p_…`).
- **Change the website name:** edit `place_name` in the place's file. Keep the old name in `aliases`.
- **Fix a district or Maps link after 5c:** edit the place's file. 5c fills a district only when the file has none; a different one is only reported (`another district "…", the place file keeps "…"`).
- **Branches** of one shop are one place, with **one** district in `area` (the first one; another branch's district is only reported). Same name but a different Maps link → 5c says **unclear** ("another branch or a different place?"): write the existing id for a branch, `"new"` for a different shop. **Limit:** the place keeps only its **first** Maps link, and the website file shows only **one** district (the first); other branches' links stay only in their clips (Capstone 2: one district and link per branch).

---

## Where we are now

_Last updated: 2026-12-03_

| Stage | Script | Status |
|---|---|---|
| 1. Collect (one link or a list, duplicates removed) | `stage1_new_clip.py` | ✅ |
| 2. Audio + caption + cover picture | `stage2_get_audio.py` | ✅ (on the dev DB; cover: new, waiting for the Cloudinary keys) |
| 3. Transcript | `stage3_transcribe.py` | ✅ |
| 4. Places (transcript + caption, prompt v5) | `stage4_extract_places.py` | ✅ (Phnom Penh check planned) |
| 5b. Team review | by hand, checked by `stage5b_validate_clips.py` | ✅ |
| 5c. Match places (one file per place; one person at a time) | `stage5c_match_places.py` | ✅ |
| 5d. Photos for new places (1–5, on Cloudinary) | `stage5d_add_photo.py`, checked by `stage5d_check_photos.py` | ✅ (waiting for the Cloudinary keys) |
| 6. Final dataset (with photos, video links and covers) | `stage6_build_final_dataset.py` | ✅ |
| R. Review page: do 5b–6 in the browser (one page, one clip at a time) | `tvna/web/app.py` + `tvna/web/static/` | ✅ |
| B. Dev database (schema + migrations) | `tvna/db/migrations/*.sql`, `tvna/db/import_dev.py` | ✅ (dev DB; final_dataset table added 2026-12-05) |

**The review page (Step R):** `python -m tvna.web.app` opens a local page (this computer only, `http://127.0.0.1:8765`). It is one page with a sidebar of clips; you pick a clip and take it through its current step in order — **Clean** (5b: verify or reject each place) → **Match** (5c: give each verified place a place id, or make a new place) → **Photo** (5d: add 1–5 photos) → **Publish** (6: build the whole dataset). A clip leaves the list only once it is published (read from `final_dataset.json`). Clips and places are read from the dev database (no `--clips-dir` / `--places-dir` any more); `--dataset` points the "published" list at another file. Saving a review, Match, Photo and Publish all work on the database (step 10). The sidebar has no clip-range boxes any more (real clip ids are not numbers); use the filters. "Match" on the page is per place; the command `python -m tvna.stages.stage5c_match_places [clip ids]` matches many clips at once. At **Publish** the page first shows a preview card for each place (what the website will get), with an **Edit** button that sends it back to Clean. For a place that **already has a published row**, photos are handled in the Match step's Compare box (small previews, click to enlarge, **Add photo** opens the Photo window, max 5; a new photo reaches the row at the next Publish), so the Photo look-back shows no "Add photos" button for it. `/api/clips` marks such a place with `place_published` (true when its real `place_id` has a row in `tvna.final_dataset`; `published` still means this clip's own mention is on the row). A published clip can be edited too: turn on **Show done**, open it, change a field and click **Save and publish** (it rebuilds the website on save).

**Coming next:**
1. Dev database (Track B): B0–B2 done (connect, schema, import). Next is B3: the review page reads from the dev DB behind a flag, falling back to the JSON files.
2. Load the places into the website's database (TvNa-Prototype), once the field differences are agreed with the website team

Later: stages 2–4 refuse a clip file that is a copy of another clip; the Phnom Penh check in stage 4.

**Capstone 2 (the next milestone; noted, not built):**
- **The improvement loop:** save the team's fixes, give the known place names to Gemini as hints (so it spells a place the same way for every creator), and a test score. Done already: keep Gemini's first answer, use the TikTok caption. Until then, the team links the different names in 5b (see "Same place, other names").
- **Branches: one place, many branches, linked as one.** Each branch keeps its own district and Google Maps link, so the website shows every branch's link to click. Today a place keeps only one Maps link and the website file shows one district. (Changes the place files and `final_dataset.json`: agree with the website team first.)
- View/like/comment/share counts.
- Every plan follows one real clip through all stages.
- GitHub runs the tests on every push (CI changes only with the team's OK).

---

## Setup (once per computer)

You need **Python 3.12**, **git** and **ffmpeg** (with its `ffprobe`; tested with ffmpeg 9.0.2, iPhone HEIC photos included).

**1. Install**

```sh
# Mac
brew install python@3.12 ffmpeg
git clone https://github.com/VorngViseth/TvNa-Web.git
cd TvNa-Web
python3.12 -m venv .venv
.venv/bin/pip install -r requirements.lock.txt
cp .env.example .env
```

Windows: `py -3.12 -m venv .venv`, `.venv\Scripts\pip install -r requirements.lock.txt`, `copy .env.example .env`.

**2. Add your keys.** Open `.env` and fill in the lines below (ask the team lead). **Never commit `.env`.** Keys are like passwords: only in `.env`, never in a chat, code or a screenshot.

| Line | From | Needed for |
|---|---|---|
| `DATABASE_URL=` | the team lead (shared dev database) | everything: every stage and the review page read and write it |
| `CLOUDINARY_CLOUD_NAME=`, `CLOUDINARY_API_KEY=`, `CLOUDINARY_API_SECRET=` | the team lead (Cloudinary Console → **Settings → API Keys**) | stage 2 cover pictures and 5d place photos. Without them stage 2 still makes the audio; 5d adds nothing |
| `GEMINI_API_KEY=` | aistudio.google.com | stage 4 only. Cleaners can leave it empty |

**3. Every time you open a terminal**

```sh
cd TvNa-Web
git pull
source .venv/bin/activate      # Windows: .venv\Scripts\activate
```

This makes `python` mean the project's Python 3.12 with our exact packages (`requirements.lock.txt`). Check: `which python` ends in `.venv/bin/python`. VS Code: Cmd+Shift+P → **Python: Select Interpreter** → `./.venv`.

| You see | Fix |
|---|---|
| `command not found: python` or `No module named 'yt_dlp'` | Run `source .venv/bin/activate`, then your command again |

### Cleaners: open the review page

```sh
python -m tvna.web.app
```

Open `http://127.0.0.1:8765`. It runs on your own computer only; clips and photos are shared through the database and Cloudinary. Stop it with `Ctrl+C`.

- Pick a clip in the sidebar and do its **Clean** step (see [Stage 5b](#stage-5b-team-review) for what each field means). Pick your name in **Cleaned by**.
- Take different clips from your teammates; say in the team chat which ones. If the page says a clip "changed", someone else saved it: reload and check before saving again.
- Before any push: `python tests/run_all.py` must say `Total: N/N passed`.

---

## How to run

Run every command from the `pipeline/` folder. `python -m tvna.stages.…` runs a file inside the `tvna` folder.

```sh
source .venv/bin/activate
git pull                                                   # get the team's latest work (5c needs it)

python -m tvna.stages.stage1_new_clip --from-file links.txt --check-only   # 1. see what is new / duplicate / bad (creates nothing)
python -m tvna.stages.stage1_new_clip --from-file links.txt                # 1. create clips in the dev DB for the new videos only
python -m tvna.stages.stage2_get_audio PP-005 PP-006                       # 2. clip ids from the dev DB
python -m tvna.stages.stage3_transcribe PP-005 PP-006                     # 3. clip ids from the dev DB
python -m tvna.stages.stage4_extract_places PP-005 PP-006                  # 4. clip ids from the dev DB

# 5b. team review, by hand (see Stage 5b), then check it:
python -m tvna.stages.stage5b_validate_clips                           # 5b. check the review in the DB (changes nothing)
python -m tvna.stages.stage5c_match_places PP-005 PP-006               # 5c. clip ids from the dev DB (no ids = every clip), one person at a time
python -m tvna.stages.stage5d_check_photos                             # 5d. which new places need photos (changes nothing)
python -m tvna.stages.stage5d_add_photo tvna_p_0002 front.jpg inside.jpg --source "Google Maps" --credit "Dara S."   # 5d.
python -m tvna.stages.stage6_build_final_dataset PP-005 PP-006            # 6. publish only these clips (no ids = every clip + cleanup)
```

- Every command prints the next one. Copy it.
- Stages 1–6 use the dev DB. Stages 1–4 take clip ids; 5b, 5c and 6 take clip ids or none (= every clip); 5d takes a place id. There is no git step for places or photos: the DB is shared.
- Stages 2–4 take one or many clips. One failing doesn't stop the others.
- `--force` redoes a clip. Stages 3 and 4 never redo a clip the team already reviewed, even with `--force`.
- Every stage is safe to **run twice**: the second run changes nothing and makes no TikTok or Gemini call (one exception: a short `vt.tiktok.com` link asks TikTok once which video it is). Adding the same photo twice is refused. `--remove` and `--move` in 5d are hand edits by photo number: they print the new list, so check it instead of running them again.

### Many links at once (stages 1–4)

Put the TikTok links in a text file, one per line (blank lines and `#` lines are ignored), then:

```sh
python -m tvna.stages.stage1_new_clip --from-file links.txt --check-only   # optional: preview, creates nothing
python scripts/run_links.py links.txt                                      # no file name = links.txt
```

- It calls TikTok and Gemini and saves to the dev DB.
- Only **new** videos are run. A video already in the DB is skipped, even if its stages 2–4 never finished: run those by hand with its clip id.
- If a clip fails in stage 2, 3 or 4, the script stops after that stage and prints the clip ids. Fix the problem, then run that stage and the ones after it by hand with those ids (finished work is skipped).
- Next: review the clips on the page (`python -m tvna.web.app`).

---

## Test stages 1–6 yourself

Every stage uses the shared **dev database** (not files). There is no practice folder: what you create is real dev data, so tell the team before you try it, and use one video you really want.

```sh
source .venv/bin/activate
python -m tvna.stages.stage1_new_clip "<a TikTok link about a Phnom Penh place>"   # prints the new clip id, e.g. PP-1a2b...
python -m tvna.stages.stage2_get_audio <clip id>
python -m tvna.stages.stage3_transcribe <clip id>
python -m tvna.stages.stage4_extract_places <clip id>
python -m tvna.web.app                                    # 5b–6 in the browser: Clean, Match, Photo, Publish
python -m tvna.stages.stage5b_validate_clips <clip id>
python -m tvna.stages.stage5c_match_places <clip id>                # 5c (or "Match" on the review page)
python -m tvna.stages.stage5d_add_photo <place id> <a photo of the place> --source "Own photo" --credit "<your name>"
python -m tvna.stages.stage6_build_final_dataset <clip id>          # 6 (or "Publish" on the review page)
```

- Stages 2–4 really call TikTok and Gemini (a few free-tier calls per video). Stage 5d really uploads to the team's Cloudinary (free plan; the photo stays there, under `tvna/places/`). Stages 5b, 5c and 6 cost nothing.
- Stage 6 builds the published places from the whole DB and writes them to `tvna.final_dataset` (dev DB, one transaction) No file is written. With clip ids it publishes only those clips and deletes nothing (see Stage 6).

**After each stage, look in the DB (or on the review page):**

| After | You should see |
|---|---|
| 1 | a clip with `source.url`, `video_id`, `creator` filled; everything else `null` |
| 2 | `audio_file`, `source.caption`, `source.cover_url` filled; the WAV named in `audio_file` plays the video's sound |
| 3 | `stt.transcript` matches what is said |
| 4 | `fields`: one object per place, with `verification_status`, `missing_fields`, `flags` |
| 5b | `cleaned_by` = your name, `"verified"` |
| 5c | a new place (`tvna_p_...`); the clip's `place_id` is that id |
| 5d | the place has `photos`: one entry with a `https://res.cloudinary.com/…` link, your source and credit |
| 6 | `tvna.final_dataset` has one row with your place, its photo, `popularity: 1` |

**Then try these:**

| Try | You should see |
|---|---|
| Stage 1 again with the same link | `Duplicate: same video as <clip id>` |
| Any stage again | `Skipped`, nothing changes |
| 5c and 6 **before** you set `verified` | 5c: `waiting for review`; 6: nothing to publish |

---

## Folder layout

```
TvNa-Web/
├── README.md                     ← you are here
├── tvna/                         ← all the Python code
│   ├── stages/                   ← one script per stage (5d: stage5d_add_photo.py, stage5d_check_photos.py)
│   ├── web/                      ← the review page: app.py (server) + static/ (page files, texts_en.json = every message)
│   ├── db/                       ← store.py (read/write the dev DB), import_dev.py, migrations/ (numbered .sql files, applied once each)
│   ├── common.py                 ← shared helpers
│   ├── checks.py                 ← the rules a reviewed place must pass (5b and the review page)
│   ├── transcript.py             ← split a transcript into sentences (4 and the review page)
│   ├── matching.py               ← match places to the database (5c and the review page)
│   ├── dataset.py                ← build the published records (6 and the review page)
│   ├── review.py                 ← photo rules and the review save rules (5b, 5d)
│   └── photos.py                 ← add, move and remove photos (5d)
├── scripts/run_links.py          ← stages 1–4 for a file of links
├── requirements.txt / requirements.lock.txt              ← packages (install from the lock file)
├── .env.example                  ← copy to .env, add your key
├── data/
│   ├── reference/                ← fixed lists, set once
│   │   └── areas.json            ← the 14 Phnom Penh districts
│   ├── audio/                    ← WAVs from stage 2 (not in git)
│   ├── gemini_answers/           ← Gemini's first answer from stage 4 (never edit)
│   └── results/
│       └── final_dataset.json    ← old export, no longer updated (2026-12-08)
├── templates/                    ← empty JSON templates
├── docs/                         ← field guide, decisions, database plan, diagrams
└── tests/                        ← offline checks: python tests/run_all.py
```

The JSON files in git **are** the data: `git pull` gives you everyone's clips. Photos and covers are on Cloudinary; the files keep only their links. A **dev Postgres mirror** lives in the `tvna` schema on `tvna-research`: `tvna/db/migrations/` creates it and `python -m tvna.db.import_dev` applies the pending migrations (safe to run twice; see `docs/database-plan.md`). The importer no longer copies JSON files into the DB (removed 2026-12-05). The website repo, TvNa-Prototype, has its own Postgres database; loading our places into it is a later step.

**When a condition is not met, where does the file go?**
- **Bad link, or a duplicate in stage 1:** no file is made at all.
- **Everything else stays in `data/clips/`.** The status is written **inside** the file, per place (`rejected`, `needs_review`, `auto_added`, `verified`), because one video can have several places with different statuses. A stage that fails leaves the clip unchanged.
- Nothing is ever deleted (except the old `data/results/places.json`, moved once into `data/places/`). Only `verified` places reach `data/places/` and `final_dataset.json`.
- Full table, case by case: [docs/tvna_pipeline_explained.md, section 7](docs/tvna_pipeline_explained.md#7-folders-and-where-a-file-goes-when-a-condition-is-not-met).

---

## Stage 1: add videos

**In:** TikTok links. **Out:** one new clip in the dev database per **new** video. (Stage 1 needs `DATABASE_URL` in `.env`; see [Setup](#setup-once-per-computer).)

Put the links in a text file, one per line (blank lines and `# notes` are ignored):

```
# links for this week
https://www.tiktok.com/@motokhiev.bydm/video/7706878472664222982?is_from_webapp=1
https://vt.tiktok.com/ZSpfUj3du/
```

```sh
python -m tvna.stages.stage1_new_clip --from-file links.txt --check-only
```

**How duplicates are found:** every TikTok link has the video's number (`/video/7706878472664222982`). Stage 1 takes that number from each link (short links are expanded first) and compares it with every clip's `source.video_id` in the dev database, and with the links above it in the file. A match creates nothing, so no tokens are spent on it. The database is shared, so no `git pull` is needed for this check.

You'll see (real run, `--check-only`):

```
links.txt: 4 links
new videos, to create (1):
  line 3: https://www.tiktok.com/@example/video/7000000000000000123
duplicates, not created (2):
  line 2: https://www.tiktok.com/@motokhiev.bydm/video/7706878472664222982?is_from_webapp=1 -> same video as PP-002
  line 4: https://www.tiktok.com/@example/video/7000000000000000123 -> same video as line 3
bad links, not created (1):
  line 5: https://www.youtube.com/watch?v=abc -> only TikTok links are in scope
Run again without --check-only to create them.
Fix the bad links in the file.
```

Without `--check-only`, the new ones are created (`line 3 -> PP-005: …`) and it prints the stage 2 command. One bad link doesn't stop the others. Run the same file again: everything is a duplicate, nothing is created.

One link also works: `python -m tvna.stages.stage1_new_clip "<link>"` (add `--posted-at 2026-10-22` if you know the date; otherwise stage 2 fills it).

| Try this | You should see |
|---|---|
| A new TikTok link | `Created PP-<uuid hex>` |
| A video we have (full, short or `?…` link) | `Duplicate: same video as PP-00N` / `-> same video as PP-00N` |
| A YouTube link | `only TikTok links are in scope` |

---

## Stage 2: get the audio

**In:** the clip in the dev DB (`source.url`), by clip id. **Out:** `data/audio/PP-002.wav` (16 kHz mono), `audio_file`, `source.caption`, `source.cover_url`, `source.posted_at` in the database.

```
python -m tvna.stages.stage2_get_audio PP-002 PP-003
PP-002: saved data/audio/PP-002.wav (16 kHz, mono, 73.3 s)
  caption: This yet-to-discover restaurant, has such a dope Tteobokki.  …
  posted_at: 2026-11-11 (from TikTok)
  cover: https://res.cloudinary.com/<cloud name>/image/upload/v…/tvna/covers/PP-002.jpg
Next: python -m tvna.stages.stage3_transcribe PP-002 PP-003
```

- **DB move:** stage 2 takes clip ids and saves the clip in the dev DB.
- WAVs are not in git. For a teammate's clip, run stage 2 on it.
- No caption on the video → `source.caption` is `null`.
- **Cover picture:** the video's TikTok cover, made a 720 px wide JPG (no hidden photo data such as GPS) and put on Cloudinary as `tvna/covers/PP-NNN`. The website shows it next to the creator's mention.
- `source.cover_url`: a link = done; `null` = TikTok has no cover; `""` or missing = not saved yet, the next run tries again.
- A clip with a WAV but no caption or no cover gets only those (no video download).
- A cover that can't be saved (no Cloudinary keys, no internet) doesn't stop stage 2: the audio is still made, and the message says why.

| Try this | You should see |
|---|---|
| The same command again | `already has audio … Skipped.` |
| A deleted or private video | `Download failed: …` then `Nothing changed` |
| No Cloudinary keys in `.env` | the WAV is made, then `cover: not saved, the Cloudinary keys are not in .env` |
| Old clips (PP-002 to PP-007) after adding the keys | `reading the cover from TikTok (no download)`, then `cover: https://…` |

---

## Stage 3: get the transcript

**In:** the clip in the dev DB (by clip id) and its WAV. **Out:** `stt.transcript` (saved in the database): Khmer in Khmer script, English in English, no translation. Audio only (the caption is not used here, so the name as spoken is kept).

```
PP-002: saved transcript (30 lines, gemini-3.6-flash)
  ហែម ភូក ក៏ ឆ្ងាញ់
  បាទ ថ្ងៃ នេះ ទៅ ទៅ ៗ
  សម្រាប់ អ្នក ដែល ចូលចិត្ត ញ៉ាំ អី នៅ កន្លែង ដែល ជន ជាតិ ដើម គេ បើក ហ្មង ណា
Next: python -m tvna.stages.stage4_extract_places PP-002
```

- **DB move:** stages 3 and 4 take clip ids, so this `Next:` line runs.
- Uses `gemini-3.8-flash`; if Google is busy it retries, then switches to `gemini-3.6-flash`. This can take minutes.
- `Gemini is busy … Try this clip again later` → run the `To try only the failed clips again` command it prints.
- Music only → `[no speech]`.
- `--force` also clears the clip's places (run stage 4 again).

---

## Stage 4: find the places

**In:** the clip in the dev DB (by clip id): its transcript **and** the TikTok caption. **Out:** `extraction` and `fields` (one object per place) saved in the DB, plus a copy of Gemini's answer in `data/gemini_answers/` (**never edit it**: it shows later what Gemini got wrong).

```
PP-002: 1 place found (gemini-3.6-flash)
  - Hanjan Coffee (restaurant): needs_review, name from caption; also called Hanjang Coffee & Eatery
Next: python -m tvna.stages.stage5b_validate_clips PP-002
```

**Names:** the creator types the caption, so its spelling is usually right; speech-to-text can mishear.
- **When the TikTok caption writes the place's name, the caption's spelling wins.** That spelling goes in `place_name` (the English name if there is one).
- Example: the speaker says "Hanjang Coffee & Eatery", the caption writes "Hanjan Coffee" → `place_name` = "Hanjan Coffee".
- `place_name_alt` = every other name said or written (e.g. the misheard "Hanjang Coffee & Eatery"). Nothing is lost; the team picks in 5b.
- A place named only in the caption gets the flag `name_from_caption`. Sponsors, @accounts and #hashtags are not places (`name_is_tag`, `rejected`).
- `[no speech]` clip with a caption → read from the caption. No caption either → skipped.

**Then the code sets the status.** It counts how many of the 3 key fields are filled: name, district, opinion (`completeness`).

| Stage 4 finds | Status |
|---|---|
| no name, or the "name" is only a #hashtag or @account | `rejected` (kept, not deleted) |
| a name, but only 1 or 2 of the 3 key fields | `needs_review` |
| all 3 key fields | `auto_added` (**not** added anywhere; still waits for a person, [see above](#the-status-of-a-place)) |
| all 3, but the name is only in the caption, not said (could be a sponsor) | `needs_review` |

### `data/gemini_answers/`: Gemini's first answer

One file per clip (`PP-002.json`): the places **exactly as stage 4 made them**, before any person touches them. Nobody ever edits it.

```
data/gemini_answers/PP-002.json   ← what Gemini said (before review)
data/clips/PP-002.json            ← after the team fixed it in 5b
```

- **Why:** after 5b the clip file no longer shows what Gemini got wrong. Comparing the two files does, e.g. "Gemini said `area: null`, the team wrote the district".
- **Used by:** nothing yet. Stages 5–6 don't read it, so it doesn't change the website. It's for the improvement loop (Capstone 2): save the team's fixes, give known names to Gemini as hints, and score Gemini's accuracy.
- **Rules:** never edit it (the "before" copy would be lost). It's in git. Stage 4 `--force` writes a new one, but a clip the team already reviewed is never redone, so its copy stays.

---

## Stage 5b: team review

**Only `verified` places reach the website.** Every place Gemini found waits here until a person checks it. You do it on the review page (`python -m tvna.web.app`, see [Setup](#cleaners-open-the-review-page)); the clips live in the shared dev database.

### 1. Find a clip

In the sidebar, use the **Show** filters (All, Clean, Match, Photo, Publish, Rejected) and click a clip. The page opens one place at a time. You see the caption, the words spoken in the video (yellow = about this place), the flags and the form to fill. A clip leaves the list once it is published.

To see the list in the terminal instead (it changes nothing): `python -m tvna.stages.stage5b_validate_clips`, or add a clip, like `python -m tvna.stages.stage5b_validate_clips PP-002`. It shows what still needs review, what is ready, what is rejected, and any mistakes.

### 2. What the status and flags mean

Each place has a **status**:

| Status | In simple words |
|---|---|
| `needs_review` | Something is missing or not sure. Please check it |
| `auto_added` | Looks complete, but please still check it. It is **not** on the website yet |
| `verified` | A person checked it. It goes on to Match |
| `rejected` | Not a place for the website. The page asks you to write why. Find these under **Rejected** |

A **flag** is a yellow warning on the page: "please double-check this". It does not mean the place is wrong.

| Flag | What to do |
|---|---|
| `name_from_caption` | The name is only in the caption, nobody says it. Check it is the place in the video, not an advert |
| `asr_spelling_or_uncertain_name` | The name may be spelled wrong (the computer heard it). Search it on Google Maps |
| `area_not_in_areas_list` | The area is not one of our districts. Pick the right district |
| `low_confidence_field` | The type, price or district may be wrong. Check them |
| `evidence_not_found_in_transcript` | The sentence Gemini quoted is not in the video text. It may be made up. Check |
| `no_valid_segment_ids` | Gemini pointed to a part of the video text that does not exist. Check the text |
| `no_place_name`, `name_is_tag` | No real name, or the name is only a hashtag. Already rejected. Change it only if it really is a place |

### 3. Clean one place (watch the video, read the caption)

Fields marked `*` must be filled before you can click Verify.

1. **Name** `*`: type the right spelling, or click **Use "…"** on a better name. The old spelling is kept as another name, so we can match it later.
2. **Google Maps link** `*`: search the place on Google Maps. Check the name, photos and address. Click Share and paste the link.
3. **District** `*`: find it in the Maps address. Use the same spelling as the list on the page. A neighbourhood like "BKK1" or "Toul Tompoung" is not a district. One district per place for now.
4. **Other fields** (type, price, opinion…): fill them only if the video or caption says it. If you don't know, leave it empty. **Category:** tick every one that fits (none ticked = empty). The menu takes one item per line; nothing typed = empty.
5. **Other names:** add every name you hear, read or see for this place (Khmer, English, the shop sign, another spelling). The computer cannot tell that a Khmer name and an English name are the same shop, so these names and the Maps link are how we connect them.
6. **Same place?** If the page shows a similar place we already have, check it is the same shop. Then click **Use its Maps link**. A wrong link joins your clip to the wrong place.
7. **Your name** `*` (pick it first) and a short note, for example "district from Google Maps".
8. **Decide:**
   - **Verify:** everything with `*` is filled and you checked it. If the button is grey, a `*` field is still empty.
   - **Reject:** not a place, not in Phnom Penh, or wrong. You must write why.
   - **Save and next:** keep your work and decide later. If you could not find the place yet, write what you tried in the note. It stays out of the website for now.

If the page says the clip "changed since you opened it", someone else saved it. Click **Reload this clip** and do your change again.

### 4. Check your work

When your clips are done, run `python -m tvna.stages.stage5b_validate_clips`. It should say `problems (0)`. Every place should be ready (verified), rejected, or held back with a note. Next step: **Match** on the same page.

---

## Stage 5c: match places

**In:** `verified` places (one person at a time, see the team rule in [How `place_id` works](#how-place_id-works)). **Out:** a `place_id` for each, and one file per real place in `data/places/`, with all its names in `aliases`.

So two clips about the same café count as **one place**. How it decides, and what to do with **unclear** or a **wrong match**: [How `place_id` works](#how-place_id-works).

```
new (1):
  PP-003.json  "Luv selfie booth" -> tvna_p_…
waiting for review (1):
  PP-002.json  "Hanjan Coffee" (verification_status "needs_review")
```

- **Waiting for review:** not checked in 5b yet. Nothing changes for it.
- When a clip calls a known place something else, 5c says `website name stays "…"` (the name in its place file).

---

## Stage 5d: photos for new places

**In:** places with **0 photos**: new places from 5c, and places made before 5d existed (e.g. Beans Barley). `stage5d_check_photos.py` lists them all. **Out:** 1–5 photos saved on the place in the dev DB. Photo 1 is the main one on the website. A place needs at least 1 to be published (stage 6 leaves it out until then).

```sh
python -m tvna.stages.stage5d_check_photos        # problems / need photos (with the name and Maps link) / ready
python -m tvna.stages.stage5d_add_photo tvna_p_0002 front.jpg "https://lh3.googleusercontent.com/..." --source "Google Maps" --credit "Dara S."
python -m tvna.stages.stage5d_add_photo tvna_p_0002 --move 3 --to 1     # make photo 3 the main one
python -m tvna.stages.stage5d_add_photo tvna_p_0002 --remove 2          # a wrong photo (asks first; the picture stays on Cloudinary)
```

- **A photo** is a file or an **image link** (on Google Maps: open the photo, right-click → *Copy image address*). A web page link is refused and says this.
- **Each photo is checked:** JPG, PNG, WebP or HEIC; 20 MB at most; not the same picture twice; 5 at most. Then it becomes a 1200 px JPG **without hidden photo data** (no GPS, no camera info), goes to Cloudinary as `tvna/places/<place_id>-<code>`, and is saved as `{url, source, credit, sha256}`. `sha256` is the picture's fingerprint, used to refuse the same picture twice.
- **`--source`:** `"Google Maps"`, `"Shop's own page"`, `"Own photo"` or `"Other: <where>"`. **`--credit`:** who took or posted it (optional). Google Maps photos belong to the person who posted them, so the source and credit let us find and swap them later.
- Several photos in one command: each is tried, a bad one is said and skipped, the rest are added (exit code 1 if any failed).
- A place file changed by someone else during an upload is refused: `git pull` and add the photo again.
- Commit and push the place files right after.

**Which photos (the photo guide):**

| Photo | What |
|---|---|
| 1 (the main one) | the front, with the shop's sign, so people recognise it from the street |
| 2 | inside: the seats, the room |
| 3 | a dish or drink they are known for (the one in the video, if you can) |
| 4–5 | optional: more food, the menu, the view |

- **Avoid:** blurry or dark photos; screenshots with app buttons or text on top; a person's face as the main subject; a photo of another branch or another shop.
- **From Google Maps:** search the place (or open its Maps link from the checker) → **Photos** → open a photo → right-click it → **Copy image address** → paste that link in the command. The source is `"Google Maps"`, the credit is the name shown on the photo.
- **Your own photo:** add the file; the source is `"Own photo"`, the credit is your name. Phone photos (HEIC) work; the hidden GPS data is removed.

---

## Stage 6: final dataset

**In:** the clips and places in the dev DB + `areas.json` (`python -m tvna.stages.stage6_build_final_dataset [PP-id ...]`, no ids = every clip that is not a `duplicate_of`). **Out:** one record per place, written to the dev DB table `tvna.final_dataset` (no ids only):

- **one name** (`place_name` from the place file); other names never reach the website
- **one district** in `area` (text, or `null`): the one in the place file, else the first one from the clips. Clips naming other districts → a warning (one district per branch: Capstone 2)
- `category`, `price_range`, `opening_hours`, `menu_items`: every different value from all clips
- `photos`: 1–5 from the place file (`url`, `source`, `credit`; photo 1 is the main one)
- `mentions`: one per clip (`clip_id`, `creator`, `video_url` = the TikTok link, `cover_url` = its cover picture or `null`, `speaker_opinion`)
- `popularity`: number of different creators who posted about it

Only `verified` places with a `place_id` **and at least 1 photo** are published (no photo yet → a warning with the 5d command; a mistake in the photo list → a warning pointing to `stage5d_check_photos.py`). If **every** verified place still needs a photo, it stops and keeps the old file (no empty website file). A video link or cover that isn't an `https://` link is published as `null` with a warning. It warns about the rest, when clips disagree (e.g. two price ranges), and about a value that isn't text (a number typed by hand is published as text, e.g. `"5"`). It rebuilds the file from scratch each time. No places in the DB yet → it says to run 5c first.

**The table `tvna.final_dataset`:** a run with no clip ids writes it in **one transaction**: new places are added from the clips; a place that **already has a row keeps its 8 team fields** (`place_name`, `category`, `price_range`, `area`, `area_description`, `google_maps_url`, `opening_hours`, `menu_items`) and only its `popularity`, `photos` and `mentions` are refreshed from the clips; and places no longer published (or no longer verified) are **deleted**. So once a place is published the table is the master for those 8 fields — a later clip, or a fix in Clean, does not change them (the team shapes them in the Compare box; see `docs/decisions.md`, 2026-12-05). A place whose row did not change keeps its `published_at`, so running twice changes nothing. The row has the same fields as the file, except a mention holds only `clip_id` and `speaker_opinion` (creator, video link and cover are read from `tvna.clips`). If no verified place has a photo yet it stops before touching the table or the file; if no place is verified at all, the table is emptied. With clip ids the build is partial, so only the file is written and the table is not touched. The output ends with `database: N added, N changed, N removed, N unchanged`.


**Publish only some clips:** `stage6 PP-id PP-id` (and the Publish button, which sends the open clip) publishes **only those clips**. Their places are added or refreshed; **only those clips** become new mentions (a ready clip you did not name stays unpublished); mentions already in a row stay, and `popularity` is counted from them all. **Nothing is deleted**: a place that lost its photo or its `verified` status stays on the website until someone runs stage 6 with no ids (the full run, which also removes). If a named clip's place has no photo, nothing is written and the 5d command is shown. The output ends with the same `database:` line.

**On the review page:** the Publish step shows the preview before you build, and an edit of a published place publishes that clip again on save (see [The team's flow](#the-teams-flow)). The preview is read-only and uses every clip, so its records and warnings match the build.

> **Website team:** since 2026-12-08 stage 6 writes only the `tvna.final_dataset` table. `data/results/final_dataset.json` is no longer updated. Read the table; a mention there keeps `clip_id` and `speaker_opinion`, so join `tvna.clips` for creator, video link and cover.
>
> Earlier changes: since 2026-11-18 the file is at **`data/results/final_dataset.json`** (it was `data/final_dataset.json`). It has **no `place_name_alt`** (since 2026-11-17). Use `place_name`. `area` is **one district as text** (e.g. `"Chamkar Mon"`) or `null`, not a list, in every file (since 2026-11-18). New on 2026-11-28: `photos` (`[{url, source, credit}]`, 1–5, the first is the main one) and, in each mention, `video_url` and `cover_url` (or `null`); a place with no photo yet is not in the file. Fields: `templates/tvna_final_dataset_template.json`.

---

## The team's flow

```
4 ─► Clean (5b) ─► Match (5c) ─► Photo (5d) ─► Publish (6)
```

Everything after stage 4 is done on the review page, one clip at a time, in this order. Clips, places and photos live in the shared dev database and Cloudinary: **no git step** for them.

1. **Split the clips:** agree in the team chat who takes which clips (use the sidebar filters). Two people on one clip: the second save gets a "changed" message, so reload and check.
2. **Clean (5b):** verify, reject or save each place (see [Stage 5b](#stage-5b-team-review)).
3. **Match (5c):** give each verified place a place id: pick the same place from the place files, or make a **New place**. Say in the team chat before you start; **one person at a time** (see [How `place_id` works](#how-place_id-works)).
4. **Photo (5d):** add 1 to 5 photos for each new place, with a source and a credit. A verified place with no photo is left out until it gets one.
5. **Publish (6):** check the preview cards (each place as the website will show it; **Edit** sends one back to Clean), then click Publish: it publishes **only the open clip** into `tvna.final_dataset`. A clip you did not open is never published. Safe to run again.
6. **Fix a published place:** turn on **Show done**, open the clip and pick the place. Change the field and click **Save and publish**; the website is rebuilt (up to 3 minutes). Name, district and Maps link also update the place record (the old name is kept as another name). If the rebuild fails, the page says so and offers **Retry publish**; your edit is already saved.

The terminal commands in [How to run](#how-to-run) do the same steps for many clips at once.

---

## Team rules

**Collecting**
- New clips go straight into the shared dev database: no git step. Say in the team chat when you add a batch.
- Collect with `--from-file … --check-only` first. Only new videos go on to stages 2–4.

**Data**
- Missing = `null`. Never `""`, "N/A" or "Unknown".
- Districts exactly as in `data/reference/areas.json` ("Boeung Keng Kang" ≠ "Boeng Keng Kang").
- Only a person sets `verified`. Only `verified` places get a `place_id` and reach the website.
- The caption's spelling of a name wins over the spoken one. One name per place on the website; other names are kept for matching only.
- Never edit `data/gemini_answers/`. Clips are never deleted.

**Photos**
- 1 to 5 per place, photo 1 is the main one. Always with `--source` and `--credit`, so a photo can be found and swapped later.
- For places with no photos yet. A wrong photo: `--remove` it, then add the right one. Collecting better photos for a place that already has good ones is for Capstone 2.
- Never put the Cloudinary secret anywhere but `.env`.

**Git and safety**
- Never commit `.env`, videos or WAVs (`.gitignore` blocks them). Never put your API key in code.
- Before every push: `python tests/run_all.py` must say `Total: N/N passed`. The tests use a fake TikTok, Gemini and Cloudinary, cost nothing and never touch `data/`.
- Every "skip if already done" check is tested with a filled value, `null`, `""` and a missing key, and a second run must change nothing and call nothing.

---

## More detail

- [`docs/tvna_pipeline_explained.md`](docs/tvna_pipeline_explained.md): the whole pipeline explained for the supervisor: each stage (input, output, when it continues), statuses, folders, key takeaways, limits.
- [`docs/tvna_field_guide.md`](docs/tvna_field_guide.md): every field, who fills it, value rules, category list.
- [`docs/decisions.md`](docs/decisions.md): key decisions and why.
- [`docs/tvna_data_model.mmd`](docs/tvna_data_model.mmd): how the JSON files connect (picture: `docs/tvna_data_model.png`; overview picture: `docs/tvna_pipeline_overview.png`, from `docs/tvna_pipeline_overview.html`).
