#!/usr/bin/env python3
"""Look at the review page with a made-up clip that has TWO places. Everything lives in memory: no database, no
files, nothing is saved when you stop it (Publish writes only to a temp file). Not a test; run_all ignores it.

Usage:
    python tests/demo_two_places.py [--port 8766]
"""
import argparse
import json
import sys
import tempfile
from pathlib import Path

PIPE = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(PIPE))
sys.path.insert(0, str(PIPE / "tests"))

import tvna.web.app as app  # noqa: E402
import tvna.stages.stage5c_match_places as s5c  # noqa: E402
from fake_stores import FakeClipStore, FakePlaceStore, connect  # noqa: E402

TRANSCRIPT = ("Today we visit two places in Phnom Penh.\n"
              "First, Demo Brew Cafe near the river. The iced latte is great and the staff are friendly.\n"
              "Then we walk to Sample Noodle House. The beef noodle soup is cheap, only three dollars!")


def place(**over):
    p = json.loads((PIPE / "templates/tvna_clip_place_template.json").read_text(encoding="utf-8"))
    p.update(verification_status="needs_review", completeness=0.5, missing_fields=["area", "google_maps_url"],
             flags=["name_from_caption"], confidence={"place_name": "high", "category": "high", "price_range": None,
                                                      "area": None})
    p.update(over)
    return p


def main():
    ap = argparse.ArgumentParser(description="The review page with a fake clip that has two places.")
    ap.add_argument("--port", type=int, default=8766)
    args = ap.parse_args()
    clips, places = FakeClipStore(), FakePlaceStore()
    connect(clips, places, s5c)
    clip = json.loads((PIPE / "templates/tvna_clip_template.json").read_text(encoding="utf-8"))
    clip["clip_id"] = "PP-demo0001"
    clip["source"].update(url="https://www.tiktok.com/@demo/video/0000000000000000001", video_id="0000000000000000001",
                          platform="tiktok", creator="@demo", caption="Two good stops in Phnom Penh #demo")
    clip["stt"]["transcript"] = TRANSCRIPT
    clip["extraction"] = {"method": "demo", "model": "demo", "prompt_version": "demo"}
    clip["fields"] = [
        place(place_name="Demo Brew Cafe", category="cafe", speaker_opinion="Great iced latte, friendly staff.",
              evidence_text="The iced latte is great and the staff are friendly.", segment_ids=[1]),
        place(place_name="Sample Noodle House", category="restaurant", price_range="$3",
              speaker_opinion="Cheap beef noodle soup.", evidence_text="The beef noodle soup is cheap, only three dollars!",
              segment_ids=[2]),
    ]
    clips.save(clip)
    # an existing place, so the Match step has a "same place?" suggestion for place 2
    places.save({"place_id": "tvna_p_demo0001", "place_name": "Sample Noodle House 2", "aliases": [],
                 "area": "Chamkar Mon", "google_maps_url": None, "photos": []})
    dataset = Path(tempfile.mkdtemp(prefix="tvna-demo-")) / "final_dataset.json"
    try:
        server = app.ReviewServer(args.port, clips, places, app.AREAS_FILE, dataset_file=dataset)
    except OSError:
        sys.exit(f"Port {args.port} is busy. Try --port {args.port + 1}.")
    print(f"Demo (in memory, nothing is saved): http://127.0.0.1:{server.server_port}/#PP-demo0001\nCtrl-C to stop.",
          flush=True)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        server.server_close()


if __name__ == "__main__":
    main()
