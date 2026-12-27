import json
import sqlite3
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

from .evaluations import evaluate_sample
from .queries import InvalidFilter, cohort_result, open_store, quality_report, result_for, store_info, study_count


WEB = Path(__file__).resolve().parent.parent / "web"
ASSETS = {
    "/": ("index.html", "text/html; charset=utf-8"),
    "/style.css": ("style.css", "text/css; charset=utf-8"),
    "/app.js": ("app.js", "text/javascript; charset=utf-8"),
}
READS = {
    "/api/status": store_info,
    "/api/study": lambda db: result_for(study_count(db)),
    "/api/quality": quality_report,
}


def handler_for(database):
    class Handler(BaseHTTPRequestHandler):
        def log_message(self, format, *args):
            return

        def respond(self, status, content_type, body):
            self.send_response(status)
            self.send_header("Content-Type", content_type)
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Cache-Control", "no-store")
            self.send_header("X-Content-Type-Options", "nosniff")
            self.send_header("Referrer-Policy", "no-referrer")
            self.send_header("Content-Security-Policy", "default-src 'self'; frame-ancestors 'none'; base-uri 'none'; form-action 'self'")
            self.end_headers()
            self.wfile.write(body)

        def json_response(self, status, result):
            self.respond(status, "application/json; charset=utf-8", json.dumps(result).encode("utf-8"))

        def run_query(self, query):
            try:
                if not database.is_file():
                    self.json_response(503, {"error": "Load a dataset before running queries."})
                    return
                with open_store(database) as db:
                    self.json_response(200, query(db))
            except InvalidFilter as exc:
                self.json_response(400, {"error": str(exc)})
            except (sqlite3.Error, ValueError):
                self.json_response(500, {"error": "The data store could not answer this query."})

        def do_GET(self):
            if self.path in ASSETS:
                name, media_type = ASSETS[self.path]
                asset = WEB / name
                if asset.is_file():
                    self.respond(200, media_type, asset.read_bytes())
                    return
            if self.path in READS:
                self.run_query(READS[self.path])
                return
            if self.path == "/api/evaluations":
                try:
                    self.json_response(200, evaluate_sample())
                except (OSError, sqlite3.Error, ValueError):
                    self.json_response(500, {"error": "The isolated evaluation run could not complete."})
                return
            self.json_response(404, {"error": "Page or endpoint not found."})

        def do_POST(self):
            if self.path != "/api/cohorts":
                self.json_response(404, {"error": "Endpoint not found."})
                return
            if self.headers.get_content_type() != "application/json":
                self.json_response(415, {"error": "Send an application/json request."})
                return
            try:
                size = int(self.headers.get("Content-Length", "0"))
                if not 1 <= size <= 4096:
                    self.json_response(413, {"error": "Send a JSON body of at most 4 KB."})
                    return
                filters = json.loads(self.rfile.read(size))
            except (ValueError, RecursionError):
                self.json_response(400, {"error": "Send a valid JSON filter object."})
                return
            self.run_query(lambda db: cohort_result(db, filters))

    return Handler


def serve(database, port):
    with ThreadingHTTPServer(("127.0.0.1", port), handler_for(database)) as server:
        print(f"Cohort Lab is available at http://127.0.0.1:{server.server_port}", flush=True)
        server.serve_forever()
