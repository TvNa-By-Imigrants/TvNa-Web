# TvNa data pipeline

Python 3.12. Turns TikTok videos about Phnom Penh places into the `tvna.final_dataset` table in the dev database. Details: `README.md`, `docs/decisions.md`, `docs/tvna_field_guide.md`.

## Run
- `source .venv/bin/activate` first. Keys in `.env` (never commit).
- Tests: `python tests/run_all.py` must say `Total: N/N passed` before every push. Offline, no TikTok/Gemini calls.
- Checks here = `python tests/run_all.py` only. No lint, typecheck, format or build set up.
- Code is in `tvna/`. Run from the repo root: `python -m tvna.stages.<stage file name>`, review page `python -m tvna.web.app`.
- Stages: `stage1` … `stage6` run in order. One clip file per video: `data/clips/PP-NNN.json`.

## Data rules
- Missing value = `null`. Never `""`, "N/A", "Unknown".
- Districts exactly as in `data/reference/areas.json`.
- Only a person sets `verified`. Only `verified` places get a `place_id`.
- Never edit `data/gemini_answers/`. Never delete clips (move to `data/clips/duplicates/`).
- Every stage is safe to run twice: second run changes nothing, makes no API call (except: a short `vt.tiktok.com` link asks TikTok once which video it is).
- Every "skip if done" check is tested with a filled value, `null`, `""`, missing key.
- Changing a data shape or `templates/` → ask first, then update README, field guide, tests.

## Git
- Code and data commits (`data/clips`, `data/places`) go straight to `main` (user's choice, 2026-11-28; overrides the global branch rule here). Still show the push list and wait for OK.
- One person runs stage 5c at a time: `git pull` before, push after.
- Key decisions go in `docs/decisions.md`.

## Sessions and continuity
- One session per step; start the next one fresh. Don't fork a big chat for a small question (a fork re-reads the whole old chat every turn).
- Anything that must outlive the chat goes in a file, not just the reply:
  - key decisions → `docs/decisions.md`
  - progress / where a multi-part job stands → memory
  - what the next step needs to know → a short handover note in the shared side-session notes folder
- Finish each step by updating these, so the next session reads them + the code, not old chat.
