# Cleaner guide

You check places that Gemini found in TikTok videos. You do it on the **review page** in your browser. You do not run the pipeline stages. Full detail: [`README.md`](README.md).

## 1. Setup (once per computer)

You need **Python 3.12**, **git** and **ffmpeg**.

### Mac

```sh
brew install python@3.12 ffmpeg git
git clone https://github.com/VorngViseth/TvNa-Web.git
cd TvNa-Web
python3.12 -m venv .venv
.venv/bin/pip install -r requirements.lock.txt
cp .env.example .env
```

### Linux (Ubuntu / Debian)

```sh
sudo apt update
sudo apt install python3.12 python3.12-venv ffmpeg git
git clone https://github.com/VorngViseth/TvNa-Web.git
cd TvNa-Web
python3.12 -m venv .venv
.venv/bin/pip install -r requirements.lock.txt
cp .env.example .env
```

Other Linux: install Python 3.12, git and ffmpeg with your package manager, then run the same lines from `git clone`.

### Windows (PowerShell)

```powershell
winget install Python.Python.3.12 Gyan.FFmpeg Git.Git
```

Close and reopen PowerShell, then:

```powershell
git clone https://github.com/VorngViseth/TvNa-Web.git
cd TvNa-Web
py -3.12 -m venv .venv
.venv\Scripts\pip install -r requirements.lock.txt
copy .env.example .env
```

### Add your keys

Open `.env` and fill the lines the team lead gives you. Keys are like passwords: only in `.env`, never in chat, code or a screenshot. **Never commit `.env`.**

| Line | Needed for |
|---|---|
| `DATABASE_URL=` | everything: the page reads and saves clips here |
| `CLOUDINARY_CLOUD_NAME=`, `CLOUDINARY_API_KEY=`, `CLOUDINARY_API_SECRET=` | adding photos |
| `GEMINI_API_KEY=` | not needed, leave empty |

## 2. Run the review page (every time)

Mac / Linux:

```sh
cd TvNa-Web
git pull
source .venv/bin/activate
python -m tvna.web.app
```

Windows (PowerShell):

```powershell
cd TvNa-Web
git pull
.venv\Scripts\Activate.ps1
python -m tvna.web.app
```

Open **http://127.0.0.1:8765** in your browser. It runs on your computer only. Stop it with `Ctrl+C`.

| You see | Fix |
|---|---|
| `command not found: python` / `No module named ...` | Activate the venv first (the `source` / `Activate.ps1` line) |
| Port already in use | `python -m tvna.web.app --port 8766`, then open that port |
| Windows: scripts are disabled | Run `Set-ExecutionPolicy -Scope CurrentUser RemoteSigned`, then try again |

## 3. The team's flow

```
Clean ─► Match ─► Photo ─► Publish
```

1. **Split the clips.** Say in the team chat which clips you take (use the sidebar filters).
2. **Clean:** pick a clip, then verify, reject (needs a note) or save each place. Pick your name in **Cleaned by**.
3. **Match:** give each verified place a place id, or make a **New place**. Tell the team chat first: **one person at a time**.
4. **Photo:** add 1 to 5 photos for each new place, with a source (credit is optional).
5. **Publish:** check the preview cards (each place as the website will show it; **Edit** sends one back to Clean), then build the website file. One person at a time, after everyone is done.
6. **Fix a published place:** turn on **Show done**, open the clip, pick the place, change the field and click **Save and publish**. The website is rebuilt on save (up to 3 minutes); name, district and Maps link also update the place (the old name stays as another name). If the rebuild fails, click **Retry publish**; the edit is already saved.

If the page says a clip "changed", a teammate saved it: reload and check before you save.

## 4. Team rules

- Missing value = `null`. Never `""`, "N/A" or "Unknown".
- Districts exactly as in `data/reference/areas.json` ("Boeung Keng Kang", not "Boeng Keng Kang").
- Only a person verifies a place. Only verified places get a place id and reach the website.
- The caption's spelling of a name wins over the spoken one.
- Photos: 1 to 5 per place, photo 1 is the main one, always with a source; credit is optional.
- Never edit `data/gemini_answers/`. Never delete clips.
- Never commit `.env`, videos or audio files. Never share a key.
- Clips and photos live in the shared database and Cloudinary: **no git step** for your cleaning work.
- Not sure about a place? Save it with a note and ask in the team chat. Do not guess.
