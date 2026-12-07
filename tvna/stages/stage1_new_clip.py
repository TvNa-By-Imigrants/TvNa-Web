#!/usr/bin/env python3
"""Stage 1: TikTok link(s) -> new clip(s) in the dev database (from templates/tvna_clip_template.json).
Duplicates are removed here, before any clip exists, so no TikTok download or Gemini call is spent on them.
Short links (vt.tiktok.com, vm.tiktok.com) are expanded first. Each link is cleaned to
https://www.tiktok.com/@user/video/<id> and its video id is compared with every clip in the dev database
(and, with --from-file, with the links above it). A video that is already there is not added.

Usage:
    python -m tvna.stages.stage1_new_clip "https://www.tiktok.com/@user/video/7593339174695046416"
    python -m tvna.stages.stage1_new_clip "https://vt.tiktok.com/ZSpfUj3du/" --posted-at 2026-10-22
    python -m tvna.stages.stage1_new_clip --from-file links.txt --check-only   # report only, nothing created
    python -m tvna.stages.stage1_new_clip --from-file links.txt                # one link per line; blank and # lines ignored
"""
import argparse
import contextlib
import re
import sys
from datetime import date
from pathlib import Path
from typing import List, Optional, Tuple
from urllib.parse import urlsplit

import psycopg

from tvna.db.store import DbStore
from tvna.common import TEMPLATES_DIR, connect_db, follow_redirects, load_json, new_clip_id

TEMPLATE_FILE = TEMPLATES_DIR / "tvna_clip_template.json"
TIKTOK_VIDEO_URL = re.compile(r"tiktok\.com/(@[^/?#]+)/video/(\d+)")


def is_tiktok(url: str) -> bool:
    parts = urlsplit(url)
    host = parts.netloc.lower()
    return parts.scheme in ("http", "https") and (host == "tiktok.com" or host.endswith(".tiktok.com"))


def clean_tiktok_url(url: str) -> Tuple[str, str, str]:
    """Return the link without tracking parts, the creator handle and the video id."""
    m = TIKTOK_VIDEO_URL.search(url)
    if not m:
        raise ValueError("not a TikTok video link")
    handle, video_id = m.groups()
    return f"https://www.tiktok.com/{handle}/video/{video_id}", handle, video_id


def resolve(link: str) -> Tuple[str, str, str, Optional[str]]:
    """A pasted link -> (clean link, creator, video id, the short link if one was expanded).
    Raises ValueError with a short reason."""
    url = link.strip()
    if not is_tiktok(url):
        raise ValueError("only TikTok links are in scope")
    short = None
    if not TIKTOK_VIDEO_URL.search(url):
        try:
            short, url = url, follow_redirects(url, TIKTOK_VIDEO_URL, "TikTok", "video")
        except ValueError as e:
            raise ValueError(f"couldn't expand the short link ({e}). Open it in your browser and paste the "
                             "full link (.../@user/video/<number>)") from None
    return (*clean_tiktok_url(url), short)


@contextlib.contextmanager
def clip_store():
    """One dev-DB connection; each save commits on its own (autocommit), like writing a file did."""
    with connect_db() as conn:
        conn.autocommit = True
        yield DbStore(conn)


def create_clip(store: DbStore, url: str, creator: str, video_id: str, posted_at: Optional[str]) -> str:
    clip = load_json(TEMPLATE_FILE)
    clip_id = new_clip_id()
    clip["clip_id"] = clip_id
    clip["source"].update({
        "url": url,
        "video_id": video_id,
        "platform": "tiktok",
        "creator": creator,
        "posted_at": posted_at,
        "collected_at": date.today().isoformat(),
    })
    store.save(clip)
    return clip_id


def valid_date(text: str) -> str:
    try:
        return date.fromisoformat(text).isoformat()
    except ValueError:
        raise argparse.ArgumentTypeError(f"{text!r} is not a date like 2026-10-22") from None


def read_links(path: Path) -> List[Tuple[int, str]]:
    """(line number, link) for each line that has one. Blank lines and lines starting with # are skipped;
    anything after the link (a space, then a note) is ignored."""
    try:
        text = path.read_text(encoding="utf-8-sig")
    except (OSError, UnicodeDecodeError) as e:
        sys.exit(f"Can't read {path}: {e}\nNothing created.")
    return [(n, line.split()[0]) for n, line in enumerate(text.splitlines(), 1)
            if line.strip() and not line.strip().startswith("#")]


def one_link(args):
    try:
        url, creator, video_id, short = resolve(args.url)
    except ValueError as e:
        sys.exit(f"{str(e)[:1].upper()}{str(e)[1:]}: {args.url.strip()}\nNothing created.")
    if short:
        print(f"Short link expanded: {short} -> {url}")

    with clip_store() as store:
        same = store.find_by_video(video_id)
        if same:
            sys.exit(f"Duplicate: same video as {same}. Nothing created.")
        clip_id = create_clip(store, url, creator, video_id, args.posted_at)

    print(f"Created {clip_id}")
    print(f"  url:       {url}")
    print(f"  creator:   {creator}")
    print(f"  posted_at: {args.posted_at or 'null (stage 2 fills it from TikTok)'}")
    print(f"Next: python -m tvna.stages.stage2_get_audio {clip_id}")


def link_file(args):
    links = read_links(args.from_file)
    if not links:
        sys.exit(f"No links in {args.from_file}. Nothing created.")

    # 1. Resolve every link first (a short link asks TikTok once which video it is).
    resolved, bad = [], []
    for n, link in links:
        try:
            url, creator, video_id, short = resolve(link)
        except ValueError as e:
            bad.append(f"line {n}: {link} -> {e}")
            continue
        resolved.append((n, link, url, creator, video_id, short))

    # 2. Check every link, then create the new ones. The report is the same with or without --check-only.
    new, duplicates = [], []
    known = {}  # video id -> the clip in the database, or "line N" for a link above it in this file
    with clip_store() as store:
        for n, link, url, creator, video_id, short in resolved:
            same = store.find_by_video(video_id)
            if same:
                duplicates.append(f"line {n}: {link} -> same video as {same}")
                continue
            if video_id in known:
                duplicates.append(f"line {n}: {link} -> same video as {known[video_id]}")
                continue
            known[video_id] = f"line {n}"
            new.append((n, url, creator, video_id, short))

        created = []
        lines = []
        for n, url, creator, video_id, short in new:
            expanded = f" (expanded from {short})" if short else ""
            if args.check_only:
                lines.append(f"line {n}: {url}{expanded}")
                continue
            clip_id = create_clip(store, url, creator, video_id, None)
            created.append(clip_id)
            lines.append(f"line {n} -> {clip_id}: {url}{expanded}")

    print(f"{args.from_file}: {len(links)} link{'s' if len(links) != 1 else ''}")
    groups = [("new videos, to create" if args.check_only else "new videos, created", lines),
              ("duplicates, not created", duplicates),
              ("bad links, not created", bad)]
    for title, group in groups:
        print(f"{title} ({len(group)}):")
        for line in group:
            print(f"  {line}")
    if args.check_only and new:
        print("Run again without --check-only to create them.")
    if created:
        print(f"Next: python -m tvna.stages.stage2_get_audio {' '.join(created)}")
    if bad:
        sys.exit("Fix the bad links in the file." if args.check_only else
                 "Fix the bad links in the file, then run again (the clips just created are skipped as duplicates).")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("url", nargs="?", help="TikTok video link (full or short)")
    ap.add_argument("--from-file", type=Path, help="Text file with one TikTok link per line")
    ap.add_argument("--check-only", action="store_true", help="With --from-file: report only, create nothing")
    ap.add_argument("--posted-at", type=valid_date, help="Date the video was posted, e.g. 2026-10-22 "
                                                         "(one link only; stage 2 fills it otherwise)")
    args = ap.parse_args()

    if bool(args.url) == bool(args.from_file):
        ap.error("give one link, or --from-file, not both")
    if args.from_file and args.posted_at:
        ap.error("--posted-at works with one link only (stage 2 fills the date from TikTok)")
    if args.check_only and not args.from_file:
        ap.error("--check-only works with --from-file")
    try:
        if args.from_file:
            link_file(args)
        else:
            one_link(args)
    except psycopg.Error as e:
        sys.exit(f"Database error: {e}\nNothing created.")


if __name__ == "__main__":
    main()
