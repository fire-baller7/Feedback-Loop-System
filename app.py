import argparse
import json
import sqlite3
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import survey


HOST = "127.0.0.1"
PORT = 8000
MAX_BODY = 8192
STATIC = {
    "/": ("survey.html", "text/html; charset=utf-8"),
    "/survey.js": ("survey.js", "text/javascript; charset=utf-8"),
    "/survey.css": ("survey.css", "text/css; charset=utf-8"),
}


def unique_object(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise ValueError("Duplicate JSON key")
        result[key] = value
    return result


class SurveyHandler(BaseHTTPRequestHandler):
    def setup(self):
        self.request.settimeout(10)
        super().setup()

    def log_message(self, _format, *args):
        # Keep invitation credentials and survey data out of HTTP logs.
        pass

    def send_content(self, status, body, content_type):
        self.send_response(status)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("Referrer-Policy", "no-referrer")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Content-Security-Policy", "default-src 'self'; frame-ancestors 'none'; base-uri 'none'")
        self.end_headers()
        self.wfile.write(body)

    def send_json(self, status, data):
        self.send_content(status, json.dumps(data).encode("utf-8"), "application/json; charset=utf-8")

    def token(self):
        auth = self.headers.get("Authorization", "")
        scheme, _, value = auth.partition(" ")
        return value if scheme.lower() == "bearer" else ""

    def request_json(self):
        if self.headers.get("Transfer-Encoding") or self.headers.get_content_type() != "application/json":
            raise survey.SurveyError(415, "unsupported_content", "Send a JSON body with a Content-Length header.")
        lengths = self.headers.get_all("Content-Length", [])
        if len(lengths) != 1 or not lengths[0].isascii() or not lengths[0].isdigit():
            raise survey.SurveyError(400, "invalid_body", "Send a valid Content-Length header.")
        if len(lengths[0]) > 10 or int(lengths[0]) > MAX_BODY:
            raise survey.SurveyError(413, "body_too_large", "The submission exceeds 8 KiB.")
        try:
            length = int(lengths[0])
            body = self.rfile.read(length)
            if len(body) != length:
                raise ValueError("Incomplete body")
            return json.loads(body.decode("utf-8"), object_pairs_hook=unique_object)
        except TimeoutError as error:
            raise survey.SurveyError(408, "body_timeout", "The request timed out. Retry the same submission.") from error
        except (ValueError, RecursionError) as error:
            raise survey.SurveyError(400, "invalid_json", "Send valid JSON with each field listed once.") from error

    def dispatch(self, method):
        port = self.server.server_port
        valid_hosts = {f"{HOST}:{port}"}
        if port == 80:
            valid_hosts.add(HOST)
        hosts = self.headers.get_all("Host", [])
        if len(hosts) != 1 or hosts[0] not in valid_hosts:
            raise survey.SurveyError(400, "invalid_host", "Use the printed 127.0.0.1 demo address.")
        if method == "GET" and self.path in STATIC:
            filename, content_type = STATIC[self.path]
            return self.send_content(200, (survey.ROOT / "web" / filename).read_bytes(), content_type)
        if method == "GET" and self.path == "/api/survey":
            return self.send_json(200, survey.public_survey(self.server.db_path, self.token()))
        if method == "POST" and self.path == "/api/responses":
            status, result = survey.submit(
                self.server.db_path,
                self.token(),
                self.headers.get("Idempotency-Key", ""),
                self.request_json(),
            )
            return self.send_json(status, result)
        self.send_json(404, {"code": "not_found", "message": "This route is unavailable."})

    def handle_request(self, method):
        try:
            self.dispatch(method)
        except survey.SurveyError as error:
            result = {"code": error.code, "message": str(error)}
            if error.field:
                result["field"] = error.field
            self.send_json(error.status, result)
        except sqlite3.Error:
            self.send_json(503, {"code": "storage_unavailable", "message": "Storage is unavailable. Retry the same submission."})

    def do_GET(self):
        self.handle_request("GET")

    def do_POST(self):
        self.handle_request("POST")


class SurveyServer(ThreadingHTTPServer):
    def __init__(self, db_path, port):
        self.db_path = db_path
        super().__init__((HOST, port), SurveyHandler)

    def handle_error(self, request, client_address):
        # A disconnected browser can safely retry without logging any request data.
        pass


def main():
    parser = argparse.ArgumentParser(description="Run the local synthetic student feedback demo.")
    parser.add_argument("--db", type=Path, default=survey.DEFAULT_DB, help="SQLite database path")
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("init", help="Create the database and seed the demo survey")
    commands.add_parser("status", help="Print record counts from the local database")
    for name, description in (("invite", "Issue one single-use invitation"), ("serve", "Start the loopback HTTP server")):
        command = commands.add_parser(name, help=description)
        command.add_argument("--port", type=int, metavar="PORT", default=PORT)
    args = parser.parse_args()
    if hasattr(args, "port") and not 1 <= args.port <= 65535:
        parser.error("--port must be between 1 and 65535")

    try:
        if args.command == "init":
            survey.initialize(args.db)
            print(f"Demo database ready at {args.db.resolve()}")
        elif not args.db.is_file():
            parser.exit(1, "Database unavailable. Run init with the same --db option first.\n")
        elif args.command == "invite":
            token = survey.issue_invitation(args.db)
            print(f"http://{HOST}:{args.port}/#{token}")
        elif args.command == "status":
            print(json.dumps(survey.counts(args.db), indent=2))
        else:
            with SurveyServer(args.db, args.port) as server:
                print(f"Synthetic survey running at http://{HOST}:{args.port}/. Press Ctrl+C to stop.", flush=True)
                try:
                    server.serve_forever()
                except KeyboardInterrupt:
                    pass
    except (OSError, sqlite3.Error, survey.SurveyError) as error:
        parser.exit(1, f"{error}\n")


if __name__ == "__main__":
    main()
