"""Run the local dashboard and HTTP ingestion API."""

import argparse
import json
import sqlite3
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlsplit

from demo import replay
from store import Store

WEB = Path(__file__).with_name("web")
ASSETS = {
    "/": ("index.html", "text/html; charset=utf-8"),
    "/app.js": ("app.js", "text/javascript; charset=utf-8"),
    "/app.css": ("app.css", "text/css; charset=utf-8"),
}
MAX_BODY = 512 * 1024


def handler_for(store):
    class Handler(BaseHTTPRequestHandler):
        def setup(self):
            super().setup()
            self.connection.settimeout(10)

        def respond(self, status, body, content_type):
            self.send_response(status)
            self.send_header("Content-Type", content_type)
            self.send_header("Content-Length", str(len(body)))
            self.send_header("X-Content-Type-Options", "nosniff")
            self.end_headers()
            self.wfile.write(body)

        def json(self, status, value):
            self.respond(status, json.dumps(value).encode(), "application/json")

        def do_GET(self):
            url = urlsplit(self.path)
            if url.path in ASSETS:
                name, content_type = ASSETS[url.path]
                self.respond(200, (WEB / name).read_bytes(), content_type)
            elif url.path == "/api/windows":
                service = parse_qs(url.query).get("service", [None])[0]
                self.json(200, store.snapshot(service))
            else:
                self.json(404, {"error": "Route not found."})

        def do_POST(self):
            if self.path not in ("/api/events", "/api/demo"):
                self.json(404, {"error": "Route not found."})
                return
            if self.headers.get_content_type() != "application/json":
                self.json(415, {"error": "Use Content-Type: application/json."})
                return
            try:
                size = int(self.headers.get("Content-Length", "0"))
                if not 1 <= size <= MAX_BODY:
                    self.json(413, {"error": "Send 1–524288 bytes."})
                    return
                batch = json.loads(self.rfile.read(size))
                result = replay(store) if self.path == "/api/demo" else store.ingest(batch)
            except (ValueError, RecursionError) as exc:
                self.json(400, {"error": str(exc)})
                return
            except sqlite3.OperationalError:
                self.json(503, {"error": "Database temporarily unavailable. Retry the batch."})
                return
            self.json(200, result)

    return Handler


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--db", type=Path, default=Path("windowwatch.db"))
    parser.add_argument("--port", type=int, default=8000)
    parser.add_argument("--demo", action="store_true", help="Replay demo telemetry before serving.")
    args = parser.parse_args()
    store = Store(args.db)
    if args.demo:
        print(replay(store))
    with ThreadingHTTPServer(("127.0.0.1", args.port), handler_for(store)) as server:
        print(f"WindowWatch → http://127.0.0.1:{server.server_port}", flush=True)
        try:
            server.serve_forever()
        except KeyboardInterrupt:
            pass


if __name__ == "__main__":
    main()
