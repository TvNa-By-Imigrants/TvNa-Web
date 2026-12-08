#!/usr/bin/env python3
"""Stage 3: WAV -> transcript, with Gemini. Reads the clip by its id from the dev database and saves "stt" back.
Khmer is written in Khmer script and English in English letters, without translation.

Usage:
    python -m tvna.stages.stage3_transcribe PP-002
    python -m tvna.stages.stage3_transcribe PP-002 PP-003
    python -m tvna.stages.stage3_transcribe PP-002 --force      # transcribe again
"""
import argparse
import sys
import unicodedata
import wave
from pathlib import Path

import psycopg
from google.genai import types

from tvna.db.store import DbStore, clip_store
from tvna.common import (
    AUDIO_DIR,
    NO_SPEECH,
    ClipError,
    connect_db,
    display_path,
    gemini_client,
    generate_with_backup,
    has_places,
    load_clip,
    models_in_order,
    run_each_id,
    skip_reviewed,
)

# First model, then the backup when it is busy. stt.model records the one that did the work.
MODELS = ["gemini-3.8-flash", "gemini-3.6-flash"]
SETTINGS = "km+en code-switching prompt v1"
# Google allows 20 MB per request; bigger audio is uploaded with the Files API instead.
INLINE_LIMIT = 15 * 1024 * 1024
PREVIEW_LINES = 3

PROMPT = """Transcribe this audio exactly, word by word.
The speaker mixes Khmer and English (code-switching).
Rules:
- Write Khmer words in Khmer script.
- Write English words in English letters.
- Do not translate.
- Do not add words that are not spoken.
- If a part is unclear, write [unclear].
- Put each sentence on its own line.
- Do not write song lyrics or background music.
- If nobody speaks, reply only: [no speech]"""


def find_wav(clip: dict, audio_dir: Path, clip_id: str) -> Path:
    name = clip.get("audio_file")
    if not name:
        raise ClipError(f"No audio for this clip. Run stage 2 first: python -m tvna.stages.stage2_get_audio {clip_id}")
    if Path(name).name != name or not name.endswith(".wav"):
        raise ClipError(f"audio_file {name!r} should be a file name like PP-002.wav. Run stage 2 again with --force.")
    wav = audio_dir / name
    if not wav.is_file():
        raise ClipError(f"No audio: {display_path(wav)} is missing. "
                        f"Run stage 2 first: python -m tvna.stages.stage2_get_audio {clip_id}")
    return wav


def seconds(wav: Path) -> float:
    try:
        with wave.open(str(wav), "rb") as w:
            return w.getnframes() / w.getframerate()
    except (wave.Error, EOFError) as e:
        raise ClipError(f"{display_path(wav)} is not a valid WAV ({e}). Run stage 2 again with --force.") from None


def transcribe(client, wav: Path, models: list) -> tuple:
    """Return (transcript, model used). Tries each model in turn while the earlier ones are busy."""
    uploaded = None
    try:
        if wav.stat().st_size <= INLINE_LIMIT:
            audio = types.Part.from_bytes(data=wav.read_bytes(), mime_type="audio/wav")
        else:
            try:
                audio = uploaded = client.files.upload(file=str(wav), config=types.UploadFileConfig(mime_type="audio/wav"))
            except Exception as e:
                raise ClipError(f"Couldn't upload the audio to Gemini: {e}") from None
        resp, model = generate_with_backup(client, models, [PROMPT, audio])
        text = resp.text or ""
    finally:
        if uploaded:
            try:
                client.files.delete(name=uploaded.name)
            except Exception:
                pass  # Google deletes uploads after 48 hours anyway.
    text = text.strip()
    if not text:
        raise ClipError("Gemini returned no transcript. Try again later, or listen to the WAV: does it have speech?")
    if text.lower().rstrip(".") == NO_SPEECH:
        return NO_SPEECH, model
    return unicodedata.normalize("NFC", text), model


def transcribe_clip(client, store: DbStore, clip_id: str, audio_dir: Path, models: list, force: bool) -> str:
    """Save the transcript for one clip. Returns "made" or "skipped"; raises ClipError."""
    clip = load_clip(store, clip_id)

    if skip_reviewed(clip, clip_id):
        return "skipped"
    if (clip.get("stt") or {}).get("transcript") and not force:
        print(f"{clip_id}: already has a transcript. Skipped. Use --force to transcribe again.")
        return "skipped"

    wav = find_wav(clip, audio_dir, clip_id)
    print(f"{clip_id}: transcribing {display_path(wav)} ({seconds(wav):.1f} s) with {models[0]} ...", flush=True)
    text, model = transcribe(client, wav, models)

    clip["stt"] = {"tool": "gemini", "model": model, "settings": SETTINGS, "transcript": text}
    # Old places point to sentence numbers of the old transcript, so stage 4 must find them again.
    had_places = has_places(clip)
    clip["extraction"] = None
    clip["fields"] = None
    store.save(clip)
    if had_places:
        print(f"{clip_id}: old places cleared (they came from the old transcript). Stage 4 will find them again.")

    if text == NO_SPEECH:
        print(f"{clip_id}: no speech (music only). Saved the transcript as {NO_SPEECH}.")
        return "made"
    lines = text.splitlines()
    print(f"{clip_id}: saved transcript ({len(lines)} lines, {model})")
    for line in lines[:PREVIEW_LINES]:
        print(f"  {line}")
    if len(lines) > PREVIEW_LINES:
        print("  ...")
    return "made"


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("clips", nargs="+", help="Clip ids, e.g. PP-002 PP-003")
    ap.add_argument("--force", action="store_true", help="Transcribe again even if the clip has a transcript")
    ap.add_argument("--model", default=MODELS[0], help=f"Gemini model to try first (default {MODELS[0]})")
    ap.add_argument("--audio-dir", type=Path, default=AUDIO_DIR)
    args = ap.parse_args()
    models = models_in_order(args.model, MODELS)

    try:
        client = gemini_client(attempts=1)
    except ValueError:
        sys.exit("GEMINI_API_KEY is missing. Add it to .env (see README, Setup). Nothing changed.")

    try:
        with clip_store(connect_db) as store:
            run_each_id(args.clips, lambda clip_id: transcribe_clip(client, store, clip_id, args.audio_dir, models, args.force),
                        "python -m tvna.stages.stage4_extract_places {clips}")
    except psycopg.Error as e:
        sys.exit(f"Database error: {e}\nStopped the run.")


if __name__ == "__main__":
    main()
