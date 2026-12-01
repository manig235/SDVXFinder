"""Local browser interface over the existing read-only phrase search engine.

Run from the project root: python -m search_index.web
"""
import argparse
import gzip
import json
import math
import re
import sqlite3
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlsplit

from .index import connect, generation, load_chart
from .model import explicit_chart
from .search import search
from .chart_preview import preview
from .pattern_browser import browse
from .similar import similar
from .catalog import CatalogCache

from tools.database_paths import database_path

ROOT = Path(__file__).resolve().parent.parent
ASSETS = Path(__file__).with_name("web_assets")
# Saved raster transcriptions round quarter beats to six decimal places.
# This covers serialization residuals after scaling (e.g. 1/3 to 1/4),
# and is not a calibrated gameplay timing window. Source times stay intact.
WEB_BEAT_TOLERANCE = 1e-5


def finite(value, name):
    result = float(value)
    if not math.isfinite(result):
        raise ValueError(name + " must be finite")
    return result


def run_query(db, body):
    unique_songs = body.get("unique_songs", False)
    if not isinstance(unique_songs, bool):
        raise ValueError("unique_songs must be boolean")
    offset = body.get("offset", 0)
    if isinstance(offset, bool) or not isinstance(offset, int) or offset < 0:
        raise ValueError("offset must be a nonnegative integer")
    if offset and not unique_songs:
        raise ValueError("offset requires unique_songs")
    expected_generation = body.get("expected_generation")
    if offset and expected_generation is None:
        raise ValueError("expected_generation is required for later pages")
    if expected_generation is not None and str(expected_generation) != str(generation(db)):
        raise ValueError("검색 색인이 변경되었습니다. 다시 검색해주세요.")
    if body.get("mode", "chart") == "sequence":
        sequence = str(body.get("sequence", ""))
        if not sequence.strip() or len(sequence) > 4000:
            raise ValueError("버튼 배열을 1~4000자로 입력해주세요.")
        chart, end = explicit_chart(sequence, finite(body.get("step", .25), "step"),
                                    finite(body.get("bpm", 180), "bpm"), None)
        start = 0
    elif body.get("mode", "chart") == "chart":
        chart = load_chart(db, str(body.get("chart_key", "")))
        start = chart.position(str(body.get("start", "1:0")))
        end = chart.position(str(body.get("end", "2:0")))
    else:
        raise ValueError("알 수 없는 검색 방식입니다.")
    limit = int(body.get("limit", 20))
    if not 1 <= limit <= 50:
        raise ValueError("결과 수는 1~50개로 지정해주세요.")
    options = {}
    for field in ("speed_min", "speed_max"):
        options[field] = None if body.get(field) in (None, "") else finite(body[field], field)
    for field in ("mirror", "slower", "allow_same_song"):
        if field in body and not isinstance(body[field], bool):
            raise ValueError(field + " must be boolean")
        options[field] = body.get(field, False)
    result = search(db, chart, start, end, hold_mode=body.get("hold_mode", "strict"),
                    knob=body.get("knob", "any"), limit=limit,
                    beat_tolerance=WEB_BEAT_TOLERANCE, unique_songs=unique_songs,
                    offset=offset, **options)
    result["query_preview"] = preview(chart, start, end)
    return result


class Server(ThreadingHTTPServer):
    daemon_threads = True
    allow_reuse_address = True

    def __init__(self, address, db_path, taxonomy_path=None, allowed_hosts=()):
        self.db_path = db_path
        self.taxonomy_path = database_path(taxonomy_path or ROOT / "pattern_taxonomy/catalog.sqlite")
        self.search_lock = threading.Lock()
        self.catalog_cache = CatalogCache(db_path)
        super().__init__(address, Handler)
        self.allowed_hosts = {
            "127.0.0.1:" + str(self.server_port),
            "localhost:" + str(self.server_port),
        }
        self.allowed_hosts.update(host for host in allowed_hosts if host)


class Handler(BaseHTTPRequestHandler):
    def send(self, status, data, content_type="application/json; charset=utf-8", cache_control="no-store", compress=False):
        raw = data if isinstance(data, bytes) else json.dumps(data, ensure_ascii=False, allow_nan=False).encode("utf-8")
        encoded = False
        if compress:
            for item in self.headers.get("Accept-Encoding", "").split(","):
                parts = item.strip().lower().split(";")
                if parts[0] != "gzip":
                    continue
                try:
                    quality = next((float(p.strip()[2:]) for p in parts[1:] if p.strip().startswith("q=")), 1)
                except ValueError:
                    quality = 0
                if quality > 0:
                    raw = gzip.compress(raw, compresslevel=4, mtime=0)
                    encoded = True
                break
        self.send_response(status)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(raw)))
        if compress:
            self.send_header("Vary", "Accept-Encoding")
        if encoded:
            self.send_header("Content-Encoding", "gzip")
        self.send_header("Cache-Control", cache_control)
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Content-Security-Policy", "default-src 'self'; script-src 'self'; style-src 'self'; img-src 'self' data:; connect-src 'self'; frame-ancestors 'none'")
        self.end_headers()
        self.wfile.write(raw)

    def valid_host(self):
        return self.headers.get("Host", "") in self.server.allowed_hosts

    def do_GET(self):
        if not self.valid_host():
            return self.send(403, {"error": "Local access only"})
        route = urlsplit(self.path)
        if re.fullmatch(r"/jackets/[0-9a-f]{64}\.webp", route.path):
            target = ASSETS / "jackets" / route.path.rsplit("/", 1)[1]
            try:
                data = target.read_bytes()
            except FileNotFoundError:
                return self.send(404, {"error": "Jacket not found"})
            return self.send(200, data, "image/webp", "public, max-age=86400")
        assets = {"/": ("index.html", "text/html; charset=utf-8"),
                  "/app.js": ("app.js", "text/javascript; charset=utf-8"),
                  "/explorer.js": ("explorer.js", "text/javascript; charset=utf-8"),
                  "/training.js": ("training.js", "text/javascript; charset=utf-8"),
                  "/style.css": ("style.css", "text/css; charset=utf-8"),
                  "/song-meta.json": ("song-meta.json", "application/json; charset=utf-8")}
        if route.path in assets:
            name, mime = assets[route.path]
            return self.send(200, (ASSETS / name).read_bytes(), mime)
        if route.path == "/chart-renderer.js":
            return self.send(200, (ROOT / "tools/json-chart-renderer.js").read_bytes(), "text/javascript; charset=utf-8")
        if route.path not in ("/api/catalog", "/api/chart", "/api/preview", "/api/patterns"):
            return self.send(404, {"error": "Not found"})
        db = None
        try:
            db = connect(self.server.db_path, readonly=True)
            db.execute("BEGIN")
            if route.path == "/api/patterns":
                params = {k: v[0] for k, v in parse_qs(route.query).items()}
                return self.send(200, browse(db, self.server.taxonomy_path, params))
            if route.path == "/api/catalog":
                params = parse_qs(route.query)
                expected = params.get("generation", [None])[0]
                if expected is not None and str(generation(db)) != expected:
                    raise ValueError("곡 목록이 갱신되었습니다. 다시 불러와주세요.")
                offset = int(params.get("offset", [0])[0])
                limit = int(params.get("initial", params.get("limit", [10000]))[0])
                if offset < 0 or not 1 <= limit <= 10000:
                    raise ValueError("올바른 목록 범위를 지정해주세요.")
                data = self.server.catalog_cache.get(db, ASSETS / "song-meta.json", ROOT / "corpus/build-summary-all.json")
                if not params:
                    return self.send(200, data["catalog"], compress=True)
                return self.send(200, self.server.catalog_cache.page(data, offset, limit, "initial" in params), compress=True)
            key = parse_qs(route.query).get("key", [""])[0]
            chart = load_chart(db, key)
            data = chart.data
            if route.path == "/api/preview":
                params = parse_qs(route.query)
                sha = params.get("sha", [""])[0]
                if sha and sha != chart.metadata.get("source_chart_sha256"):
                    raise ValueError("검색 당시와 원본 SHA가 다릅니다. 다시 검색해주세요.")
                start = chart.position(params.get("start", ["1:0"])[0])
                end = chart.position(params.get("end", ["2:0"])[0])
                return self.send(200, preview(chart, start, end))
            self.send(200, {"key": key, "song": data["song"], "difficulty": data["difficulty"],
                            "source_chart_sha256": chart.metadata.get("source_chart_sha256"),
                            "level": data.get("displayed_level"), "source_url": data.get("source_url"),
                            "review_status": data["review_status"], "end": chart.end,
                            "measures": chart.measures, "tempos": chart.tempos,
                            "points": [{k: p[k] for k in ("q", "chips", "starts", "ends", "before", "after", "new")} for p in chart.points],
                            "counts": {k: len(data[k]) for k in ("chips", "holds", "slams")}})
        except (ValueError, KeyError, TypeError, OSError, sqlite3.Error) as exc:
            self.send(400, {"error": str(exc)})
        finally:
            if db is not None:
                db.close()

    def do_POST(self):
        if not self.valid_host():
            return self.send(403, {"error": "Local access only"})
        origin = self.headers.get("Origin")
        forwarded_scheme = self.headers.get("X-Forwarded-Proto", "http").lower()
        if forwarded_scheme not in ("http", "https"):
            return self.send(400, {"error": "Invalid forwarded protocol"})
        if origin and origin != forwarded_scheme + "://" + self.headers.get("Host", ""):
            return self.send(403, {"error": "Cross-origin requests are not allowed"})
        if self.path not in ("/api/search", "/api/similar"):
            return self.send(404, {"error": "Not found"})
        db = None
        acquired = False
        try:
            length = int(self.headers.get("Content-Length", "0"))
            if not 0 < length <= 16384:
                return self.send(413, {"error": "Request must be 1~16384 bytes"})
            body = json.loads(self.rfile.read(length))
            if not isinstance(body, dict):
                raise ValueError("JSON object required")
            acquired = self.server.search_lock.acquire(blocking=False)
            if not acquired:
                return self.send(429, {"error": "다른 검색이 실행 중입니다. 완료 후 다시 시도해주세요."})
            db = connect(self.server.db_path, readonly=True)
            db.execute("BEGIN")
            self.send(200, similar(db, self.server.taxonomy_path, body) if self.path == "/api/similar" else run_query(db, body))
        except (ValueError, KeyError, TypeError, OSError, OverflowError, sqlite3.Error) as exc:
            self.send(400, {"error": str(exc)})
        finally:
            if db is not None:
                db.close()
            if acquired:
                self.server.search_lock.release()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--port", type=int, default=18766)
    parser.add_argument("--db", type=Path, default=ROOT / "search_index/index.sqlite")
    parser.add_argument("--allow-host", action="append", default=[],
                        help="additional exact Host value accepted from a trusted reverse proxy")
    args = parser.parse_args()
    server = Server(("127.0.0.1", args.port), args.db, allowed_hosts=args.allow_host)
    print("SDVX Helper: http://127.0.0.1:%d" % server.server_port, flush=True)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        server.server_close()


if __name__ == "__main__":
    main()
