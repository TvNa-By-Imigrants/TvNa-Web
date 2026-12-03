# Review page: how to use it

The review page is a browser tool for the team. It covers preparing clips (stages 2–4), checking places, giving them IDs, adding photos and publishing the website file. New clips are added from the command line with `stage1_new_clip.py`. The JSON files in `data/` stay the source of truth — the page just edits them.

## 1. Start the server (once)

```bash
cd /home/fizz/Music/TvNa-Web
python3 -m pip install -r requirements.txt   # once, if not installed yet
sudo apt-get install ffmpeg                  # once; needed for audio and photo uploads
python3 review_app.py                        # use --port 8766 if 8765 is taken
```

If you use a virtual environment, install the requirements into it first — an empty `.venv` will give `ModuleNotFoundError: No module named 'google'`.

Open **http://127.0.0.1:8765/** (or the port you chose). The server listens only on this computer. Press Ctrl+C in the terminal to stop it.

`.env` (copy from `.env.example`) needs:
- `GEMINI_API_KEY` — for transcript and place extraction
- `CLOUDINARY_CLOUD_NAME`, `CLOUDINARY_API_KEY`, `CLOUDINARY_API_SECRET` — for photo uploads

The step bar across the top is the pipeline order: **1 Clean → 2 Match → 3 Photos → 4 Publish**.

## 2. Prepare a clip (stages 2–4)

New clips come from the command line:

```bash
python3 stage1_new_clip.py "https://www.tiktok.com/@user/video/123456789"
```

That creates `data/clips/PP-NNN.json` with only a link — no places yet. In Clean it appears as "Stage 4 hasn't run yet" with a **Prepare this clip** button.

Click **Prepare this clip** in Clean. The page runs, in the background and in order:

| Stage | Does | Adds to the clip |
|---|---|---|
| 2. Audio | downloads the TikTok audio and caption | `audio_file`, `source.caption`, `source.cover_url` |
| 3. Transcript | Gemini writes what is spoken | `stt.transcript` |
| 4. Places | Gemini finds food/hangout spots | `fields` — one record per place |

This takes minutes per clip (Gemini calls) and shows each stage's output. Only one clip can be prepared at a time; a second click is refused. Re-running is safe — stages skip clips that already have data.

If the result says **"No places found in this video (nothing to review)"**, stage 4 succeeded but Gemini found no real food/hangout places (common with ads and sponsor videos). The clip stays visible in Clean under the **All** filter with that note. Nothing is lost.

### Many clips at once: the Bulk links page

Click **Bulk links** in the page header when you have a lot of videos. It works from a text file instead of pasting links:

1. Make a `.txt` file with one TikTok link per line. Blank lines and lines starting with `#` are ignored; text after a link is treated as a note.
2. Choose the file, click **Check links** to see which are new, duplicate or bad — nothing is created.
3. Click **Create clips** to make the clip files.
4. Tick a batch (10–20 clips — **Select first 20** does this) and click **Prepare selected**. Stages 2–4 run in the background; the page shows progress. Do the next batch when it finishes.
5. Click **Open Clean** (or the Clean step) to review the places.

Up to 200 links per file. Stage 1's duplicate check runs on both Check and Create, so re-running a file is safe.

## 3. Clean (stage 5b) — check the places

Pick a clip from the left list, then a place. You see the video's caption, transcript, flags and problems on the left, and the edit form on the right.

Fill or fix:
- **Place name** and other names (one per line)
- **District** — must be one of the 14 in `data/reference/areas.json`
- **Google Maps link** — the Share link for the place
- **Cleaner note** — why you held it back, if you did
- **Your name**

Use **Same place?** to search the place files before approving, so you don't create a duplicate.

Then choose:

| Button | Status | Use when |
|---|---|---|
| **Verify** | `verified` | It's a real place in Phnom Penh, name/district/Maps link filled. It can now get an ID, photos and reach the website. |
| **Hold back** | `needs_review` | Not sure — e.g. can't find it on Maps. Needs a note. Never published until verified later. |
| **Reject** | `rejected` | Not a real place (hashtag, @account, outside Phnom Penh). Never published. |
| **Save & next** | unchanged | Only saving edits; decide the status later. |

Notes:
- Verify and Hold back/Reject need **Your name** picked first. Without it the click is refused with "Pick your name first."
- If you see **"changed since you opened it"**, someone else saved the clip (or a prepare run touched it). Click **Reload** and redo your edit.
- Empty boxes and placeholders like "N/A" are saved as `null`.
- Only verified places go on to Match. Rejected and held-back places wait.

## 4. Match (stage 5c) — give places an ID

Open **Match**, leave the range empty for every clip, click **Preview matches**. Nothing is written. The report groups places as:

- **matched** — same Maps link, name or alias as an existing place file
- **new** — no match; a new place file will be created
- **unclear** — near-identical names, different Maps links, or Khmer names; a person decides
- **unknown_id** / **waiting for review** — a hand-written ID with no file, or not verified yet

For an unclear card, take a suggested existing ID, search by name ("It's an existing place"), or say "a different place". The page re-previews after each choice. When the report looks right, click **Save matches** — this creates/updates place files and writes IDs into the clips.

Only one person runs Match at a time; a second run gets "already running". Pull before you start and push after you save.

## 5. Photos (stage 5d) — add pictures

Open **Photos**. Filter by **All / Need photos / Ready** or search by name, then click **Add photos** on a place.

In the modal you can:
- pick a file, drag & drop it, or paste an image from the clipboard;
- paste a direct image URL;
- set **source** (Google Maps, shop's own page, own photo, or "Other:") and **credit** (who took/posted it — required).

Rules: 1–5 photos per place, at most 20 MB, at least 600 px on each side, resized to 1200 px with EXIF removed, deduplicated by fingerprint. JPG, PNG, WebP and HEIC work. Photo 1 is the main one — use **Make main** to reorder. Needs the Cloudinary keys in `.env`.

## 6. Publish (stage 6) — build the website file

Open **Publish**. It shows how many places are ready (verified with a good photo) and how many are held back. Click **Build final dataset**.

This writes `data/results/final_dataset.json`. If there is nothing to publish, the old file is kept — it will never be overwritten with `[]`. For practice, start the server with `--output /tmp/practice_dataset.json` so the live website file isn't touched.

## Common problems

| Problem | What to do |
|---|---|
| A new clip shows "Stage 4 hasn't run yet" | Click **Prepare this clip** on it (needs ffmpeg and the Gemini key). |
| A clip shows "No places found in this video" | Stage 4 found nothing to review — nothing is lost; leave it or check the transcript. |
| Buttons appear to do nothing | Pick **Your name** first; if you see a stale-version message, click **Reload**. Refresh the page if it was open before a code change. |
| "ffmpeg is not installed" | `sudo apt-get install ffmpeg`, then refresh the page. |
| "Port is busy" | Start with `python3 review_app.py --port 8766`. |
| "only answers on this computer" | Open the page at `http://127.0.0.1:<port>` or `http://localhost:<port>`, not another address. |

## Safety note

The server has no login yet and is meant for **this computer only**. Don't expose it to the network until user login, CSRF protection and the private-IP block for photo links are added.
