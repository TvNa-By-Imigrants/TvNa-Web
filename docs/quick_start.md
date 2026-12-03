# From a clip to the website

A straight-through walkthrough of the review page. Clips are added from the command line first; after that, everything else happens in the browser.

## Before you start (one time)

The server must be running:

```bash
cd /home/fizz/Music/TvNa-Web
python3 review_app.py
```

Open **http://127.0.0.1:8765/** in your browser. The top bar shows four steps. You will go through them in order.

You also need, once on this computer:
- `ffmpeg` installed (`sudo apt-get install ffmpeg`)
- `.env` with `GEMINI_API_KEY` and the three `CLOUDINARY_*` keys (copy `.env.example`)

If the port is busy, start with `python3 review_app.py --port 8766` and use that number in the address.

---

## Step 0 — Create the clip (command line, once per TikTok link)

```bash
python3 stage1_new_clip.py "https://www.tiktok.com/@user/video/123456789"
```

This creates `data/clips/PP-NNN.json` with just the link — no places yet. In Clean it will say **"Stage 4 hasn't run yet"**.

For many links, use the **Bulk links** page instead: choose a `.txt` file with one link per line, click **Check links** (preview only), then **Create clips**, tick a batch of 10–20 and click **Prepare selected**. See `docs/review_guide.md` for details.

---

## Step 1 — Clean: prepare the clip, then check its places

1. Click **1. Clean** in the top bar.
2. Find your clip in the left list. It says **"Stage 4 hasn't run yet"** with a **Prepare this clip** button.
3. Click **Prepare this clip**. Wait — this downloads audio, writes the transcript and finds places. It takes a few minutes; the right side shows the current stage.
4. When it finishes, the first place opens automatically.

**If it says "No places found in this video":** Gemini found no food/hangout spots in that video (common with ads). Nothing is lost — the clip stays in the list under the **All** filter with that note. Try another video.

Now for each place on the right:

1. Check **Place name** against the transcript on the left. Fix it if Gemini got it wrong.
2. Pick the **District** from the list.
3. Find the place on Google Maps and paste its **Share link** into the Maps box.
4. Use **Same place?** if the name looks familiar — click **Use this link** to copy a link from an existing place.
5. Pick **Your name** (Titi / Rak / Reach).
6. Write a **Cleaner note** only if you are holding it back.
7. Click one of:
   - **Verify** — checked and correct. It can now move on.
   - **Hold back** — not sure / can't find it on Maps. Needs a note.
   - **Reject** — not a real place.
   - **Save & next** — keep the edits, decide later.

**What you should see:** the place moves to **Ready** in the left list. If you get "changed since you opened it", click **Reload** and redo your edit. If a click does nothing, pick **Your name** first.

Repeat for every place. Only verified places go forward.

---

## Step 2 — Match: give each verified place an ID

1. Click **2. Match** in the top bar.
2. Leave From/To empty (all clips).
3. Click **Preview matches**. Nothing is written yet.
4. Look at the report:
   - **matched** and **new** — no action.
   - **unclear** — click a suggested existing ID if it's the same shop; use **Find existing** to search by name; or click **It's a new place** if it's different. The page re-runs the preview after your choice.
5. When you're happy, click **Save matches**.

**What you should see:** new `data/places/tvna_p_NNNN.json` files for new places, and every verified place in the clip now has a `place_id`.

Only one person runs Match at a time. If someone else is running it, you get "already running" — wait and try again.

---

## Step 3 — Photos: add at least one picture per place

1. Click **3. Photos** in the top bar.
2. Click the **Need photos** filter — these are the places holding up publication.
3. Click **Add photos** on a place. A window opens.
4. In the window:
   - choose **Source** (Google Maps, shop's own page, own photo, or "Other:");
   - type **Credit** — who took or posted the picture;
   - add the picture: choose a file, drag it in, paste from the clipboard, or paste an image URL;
   - click **Upload photo**.
5. Add up to 5 photos. Click **Make main** on the one that should show first. Close the window.

**What you should see:** the place moves from **Need photos** to **Ready**. If upload fails, the error says why (usually missing Cloudinary keys, a file over 20 MB, or an image smaller than 600 px). JPG, PNG, WebP and iPhone HEIC all work.

---

## Step 4 — Publish: build the website file

1. Click **4. Publish** in the top bar.
2. You see two numbers: **ready to publish** and **held back (missing photos)**.
3. If "ready" is more than 0, click **Build final dataset**.
4. You should see **"Built final_dataset.json successfully!"** plus warnings about anything left out.

That's it. `data/results/final_dataset.json` now contains the place with its photo, video link and creator, ready for the TvNa website.

If "ready" is 0, the button is off — go back to Photos, add a picture, then come back. The old website file is never replaced with an empty list.

---

## Quick checklist

| Step | Done when |
|---|---|
| Create clip | A `PP-NNN.json` file exists for the video |
| Clean | The clip has a transcript and places; places are Verified or Rejected |
| Match | Verified places have a `place_id`; no unclear cards left |
| Photos | Every place going on the website has 1–5 photos |
| Publish | `final_dataset.json` was rebuilt successfully |

## If something looks wrong

- **New clip not in Clean** — restart the server; it re-reads the clips folder on each request.
- **Clip says "Stage 4 hasn't run yet"** — click **Prepare this clip**.
- **Clip says "No places found"** — the video had no places to review; nothing was lost.
- **Buttons do nothing** — pick **Your name**, then reload the page if it was open before a code change.
- **"changed since you opened it"** — click **Reload** and redo the edit.
- **"ffmpeg is not installed"** — `sudo apt-get install ffmpeg`, refresh the page.
- **"only answers on this computer"** — open the page at `http://127.0.0.1:8765` or `http://localhost:8765`.
