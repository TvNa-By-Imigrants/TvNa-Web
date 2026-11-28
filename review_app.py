#!/usr/bin/env python3
"""Step R: the review page's local server. Serves the page in review/ and a small JSON API, so the team can do
5b in a browser instead of editing JSON. Only on this computer (127.0.0.1); saves go through tvna_review.save_review,
with the same checks as stage5b_validate_clips.py. Every message is in review/texts_en.json.

API:
    GET  /api/clips                      every clip: id, caption start, its places with group and problem count
    GET  /api/clips/PP-002               one clip, its version, and each place's problems and next step
    POST /api/clips/PP-002/places/1      {"version": "...", "changes": {...}} -> the saved place
    GET  /api/texts                      review/texts_en.json
    GET  /api/choices                    districts, categories and the statuses a person may set

Usage:
    python review_app.py [--port 8765] [--clips-dir data/clips] [--areas data/reference/areas.json]
"""
import argparse
import json
import re
import sys
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import unquote, urlsplit

import tvna_review as tr
from stage5b_validate_clips import check_place, still_to_do
from tvna_common import AREAS_FILE, BASE_DIR, CATEGORIES, CLIPS_DIR, display_path, load_areas, load_json, text_or_none

HOST = "127.0.0.1"
DEFAULT_PORT = 8765
STATIC_DIR = BASE_DIR / "review"
STATIC_TYPES = {".html": "text/html; charset=utf-8", ".js": "text/javascript; charset=utf-8",
                ".css": "text/css; charset=utf-8", ".json": "application/json; charset=utf-8",
                ".svg": "image/svg+xml"}
MAX_BODY = 64 * 1024
CAPTION_CHARS = 100
CLIP_ID = re.compile(r"PP-[0-9]+")  # ASCII digits only: the id becomes a file name
SECURITY_HEADERS = {
    "Cache-Control": "no-store",
    "X-Content-Type-Options": "nosniff",
    "X-Frame-Options": "DENY",
    "Content-Security-Policy": "default-src 'self'; img-src 'self' https: data: blob:; frame-ancestors 'none'",
}


class ApiError(Exception):
    def __init__(self, status: int, key: str, **values):
        super().__init__(tr.text(key, **values))
        self.status = status


def place_status(place, areas) -> dict:
    """The place's group (as in stage5b_validate_clips.py), its problems and, while waiting, what is left to do."""
    if not isinstance(place, dict):
        return {"group": "problems", "problems": [tr.text("api.not_a_place")], "next_step": None}
    problems = check_place(place, areas)
    status = place.get("verification_status")
    if problems:
        group = "problems"
    elif status == "rejected":
        group = "rejected"
    elif status == "verified":
        group = "ready"
    else:
        group = "to_review"
    return {"group": group, "problems": problems, "next_step": still_to_do(place) if group == "to_review" else None}


def caption_start(clip: dict):
    source = clip.get("source")
    caption = text_or_none(source.get("caption")) if isinstance(source, dict) else None
    return caption[:CAPTION_CHARS] if caption else None


def clip_summary(path: Path, areas) -> dict:
    try:
        clip = load_json(path)
    except (OSError, ValueError) as e:
        return {"clip_id": path.stem, "error": tr.text("review.cant_read", file=display_path(path), reason=e)}
    if not isinstance(clip, dict):
        return {"clip_id": path.stem, "error": tr.text("api.not_clip", file=display_path(path))}
    fields = clip.get("fields")
    places = None
    if isinstance(fields, list):
        places = []
        for number, place in enumerate(fields, 1):
            info = place_status(place, areas)
            place = place if isinstance(place, dict) else {}
            places.append({"number": number, "place_name": place.get("place_name"),
                           "verification_status": place.get("verification_status"),
                           "group": info["group"], "problems": len(info["problems"])})
    return {"clip_id": path.stem, "caption": caption_start(clip), "places": places}


def list_clips(server, body) -> dict:
    paths = [p for p in server.clips_dir.glob("PP-*.json") if CLIP_ID.fullmatch(p.stem)]
    paths.sort(key=lambda p: int(p.stem[3:]))
    return {"clips": [clip_summary(p, server.areas) for p in paths]}


def clip_path(server, clip_id: str) -> Path:
    """Only PP-NNN files straight in the clips folder (not duplicates/, nothing outside)."""
    if not CLIP_ID.fullmatch(clip_id):
        raise ApiError(404, "api.bad_id")
    path = server.clips_dir / f"{clip_id}.json"
    if not path.is_file():
        raise ApiError(404, "api.no_clip", clip_id=clip_id, folder=display_path(server.clips_dir))
    return path


def read_one(server, body, clip_id: str) -> dict:
    try:
        raw, clip = tr.read_clip(clip_path(server, clip_id))
    except tr.ReviewError as e:
        raise ApiError(422, "api.as_is", message=str(e)) from None
    places = [{"number": n, **place_status(p, server.areas)} for n, p in enumerate(clip["fields"], 1)]
    return {"clip": clip, "version": tr.file_version(raw), "places": places}


def save_one(server, body, clip_id: str, number: str) -> dict:
    path = clip_path(server, clip_id)
    try:
        request = json.loads(body)
    except ValueError:
        raise ApiError(400, "api.bad_json") from None
    if not isinstance(request, dict) or not isinstance(request.get("version"), str) or "changes" not in request:
        raise ApiError(400, "api.bad_body")
    try:
        result = tr.save_review(path, int(number), request["changes"], request["version"], server.areas)
    except tr.StaleVersion as e:
        raise ApiError(409, "api.as_is", message=str(e)) from None
    except tr.ReviewError as e:
        raise ApiError(400, "api.as_is", message=str(e)) from None
    info = place_status(result["place"], server.areas)
    return {**result, "group": info["group"], "next_step": info["next_step"]}


def texts(server, body) -> dict:
    return load_json(tr.TEXTS_FILE)


def choices(server, body) -> dict:
    return {"areas": server.areas, "categories": CATEGORIES, "statuses": tr.PERSON_STATUSES}


ROUTES = [
    ("GET", re.compile(r"/api/clips"), list_clips),
    ("GET", re.compile(r"/api/clips/([^/]+)"), read_one),
    ("POST", re.compile(r"/api/clips/([^/]+)/places/([0-9]{1,4})"), save_one),
    ("GET", re.compile(r"/api/texts"), texts),
    ("GET", re.compile(r"/api/choices"), choices),
]


class Handler(BaseHTTPRequestHandler):
    server_version = "tvna-review"
    sys_version = ""

    def do_GET(self):
        self.answer("GET")

    def do_POST(self):
        self.answer("POST")

    def answer(self, method: str) -> None:
        route = urlsplit(self.path).path
        try:
            body = self.read_body() if method == "POST" else b""
            self.check_from_here(method)
            if route.startswith("/api/"):
                self.send(200, json.dumps(self.call_api(method, route, body), ensure_ascii=False).encode(),
                          STATIC_TYPES[".json"])
            elif method != "GET":
                raise ApiError(405, "api.wrong_method", method=method)
            else:
                self.send_static(route)
        except ApiError as e:
            self.send(e.status, json.dumps({"error": str(e)}, ensure_ascii=False).encode(), STATIC_TYPES[".json"])
        except Exception as e:  # one bad request must not stop the page for everyone
            sys.stderr.write(f"error {type(e).__name__} on {method} {route}\n")
            message = tr.text("api.server_error")
            self.send(500, json.dumps({"error": message}, ensure_ascii=False).encode(), STATIC_TYPES[".json"])

    def read_body(self) -> bytes:
        """The whole body is read before any answer, so the browser always gets it (no reset connection)."""
        length = self.headers.get("Content-Length", "0")
        if not (length.isascii() and length.isdigit()):
            raise ApiError(400, "api.bad_length")
        if int(length) > MAX_BODY:
            raise ApiError(413, "api.too_big", max=MAX_BODY // 1024)
        return self.rfile.read(int(length))

    def check_from_here(self, method: str) -> None:
        """Refuse other websites: the Host must be this server (no DNS tricks), a browser's Origin must be this
        page, and a POST must be JSON (a form on another site can't send that without asking first)."""
        here = {f"{HOST}:{self.server.server_port}", f"localhost:{self.server.server_port}"}
        host = (self.headers.get("Host") or "").lower()
        origin = self.headers.get("Origin")
        if host not in here or (origin is not None and origin.lower() not in {f"http://{h}" for h in here}):
            raise ApiError(403, "api.not_local")
        content_type = (self.headers.get("Content-Type") or "").split(";")[0].strip().lower()
        if method == "POST" and content_type != "application/json":
            raise ApiError(403, "api.not_json_post")

    def call_api(self, method: str, route: str, body: bytes) -> dict:
        found = [(m, match, work) for m, pattern, work in ROUTES if (match := pattern.fullmatch(route))]
        if not found:
            raise ApiError(404, "api.no_route")
        for m, match, work in found:
            if m == method:
                return work(self.server, body, *match.groups())
        raise ApiError(405, "api.wrong_method", method=method)

    def send_static(self, route: str) -> None:
        name = unquote(route).lstrip("/") or "index.html"
        parts = Path(name).parts
        if ".." in parts or "\\" in name or "\0" in name:
            raise ApiError(404, "api.no_route")
        path = (self.server.static_dir / name).resolve()
        if not path.is_relative_to(self.server.static_dir) or not path.is_file() or path.suffix not in STATIC_TYPES:
            raise ApiError(404, "api.no_route")
        self.send(200, path.read_bytes(), STATIC_TYPES[path.suffix])

    def send(self, status: int, data: bytes, content_type: str) -> None:
        self.send_response(status)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(data)))
        for key, value in SECURITY_HEADERS.items():
            self.send_header(key, value)
        self.end_headers()
        self.wfile.write(data)

    def log_request(self, code="-", size="-"):
        """Only the method, the route and the code: never a body, a query or a name."""
        sys.stderr.write(f"{self.command} {urlsplit(self.path or '').path} {getattr(code, 'value', code)}\n")

    def log_message(self, format, *args):
        pass  # the default lines can hold the raw request


class ReviewServer(ThreadingHTTPServer):
    daemon_threads = True

    def __init__(self, port: int, clips_dir: Path, areas_file: Path, static_dir: Path = STATIC_DIR):
        self.clips_dir = Path(clips_dir).resolve()
        self.static_dir = Path(static_dir).resolve()
        self.areas = load_areas(areas_file)
        super().__init__((HOST, port), Handler)


def main():
    ap = argparse.ArgumentParser(description="The review page, on this computer only.")
    ap.add_argument("--port", type=int, default=DEFAULT_PORT)
    ap.add_argument("--clips-dir", type=Path, default=CLIPS_DIR)
    ap.add_argument("--areas", type=Path, default=AREAS_FILE)
    args = ap.parse_args()
    if not args.clips_dir.is_dir():
        sys.exit(tr.text("app.no_clips_dir", folder=display_path(args.clips_dir)))
    try:
        server = ReviewServer(args.port, args.clips_dir, args.areas)
    except OSError:
        sys.exit(tr.text("app.port_busy", port=args.port, other=args.port + 1))
    print(tr.text("app.started", url=f"http://{HOST}:{server.server_port}/"), flush=True)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print(tr.text("app.stopped"))
    finally:
        server.server_close()


if __name__ == "__main__":
    main()
