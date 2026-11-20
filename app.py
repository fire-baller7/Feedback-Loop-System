import argparse
import getpass
import json
import socket
import time
import sqlite3
import sys
from http.cookies import CookieError, SimpleCookie
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs

import admin
import dashboard_demo
import survey
import workflow


HOST = "127.0.0.1"
PORT = 8000
MAX_BODY = 8192
STATIC = {
    "/": ("survey.html", "text/html; charset=utf-8"),
    "/survey.js": ("survey.js", "text/javascript; charset=utf-8"),
    "/survey.css": ("survey.css", "text/css; charset=utf-8"),
    "/admin": ("admin.html", "text/html; charset=utf-8"),
    "/admin/": ("admin.html", "text/html; charset=utf-8"),
    "/admin.js": ("admin.js", "text/javascript; charset=utf-8"),
    "/admin.css": ("admin.css", "text/css; charset=utf-8"),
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

    def send_content(self, status, body, content_type, headers=()):
        self.send_response(status)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("Referrer-Policy", "no-referrer")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Content-Security-Policy", "default-src 'self'; frame-ancestors 'none'; base-uri 'none'")
        for name, value in headers:
            self.send_header(name, value)
        self.end_headers()
        self.wfile.write(body)

    def send_json(self, status, data, headers=()):
        self.send_content(status, json.dumps(data).encode("utf-8"), "application/json; charset=utf-8", headers)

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

    def admin_token(self):
        cookie = SimpleCookie()
        try:
            cookie.load(self.headers.get("Cookie", ""))
        except CookieError:
            return ""
        entry = cookie.get(admin.COOKIE_NAME)
        return entry.value if entry else ""

    def admin_dispatch(self, method, host):
        path, _, query = self.path.partition("?")
        db_path = self.server.db_path
        token = self.admin_token()
        if method == "POST":
            if self.headers.get_all("Origin", []) != [f"http://{host}"]:
                raise survey.SurveyError(403, "invalid_origin", "Use the dashboard to make this change.")
        if method == "POST" and path in ("/api/admin/login", "/api/admin/logout"):
            if path.endswith("/login"):
                self.server.login_limiter.check()
                token = admin.login(db_path, self.request_json(), token)
                max_age = admin.SESSION_SECONDS
            else:
                admin.logout(db_path, token)
                token, max_age = "", 0
            cookie = f"{admin.COOKIE_NAME}={token}; Path=/api/admin; Max-Age={max_age}; HttpOnly; SameSite=Strict; Secure"
            return self.send_json(200, {}, (("Set-Cookie", cookie),))
        if method == "GET" and path == "/api/admin/schools":
            return self.send_json(200, admin.list_schools(db_path, token))
        if path == "/api/admin/workflow" or (method == "GET" and path == "/api/admin/report"):
            try:
                scope = parse_qs(query, strict_parsing=True, max_num_fields=2)
                if set(scope) != {"school", "period"} or any(len(values) != 1 for values in scope.values()):
                    raise ValueError()
            except ValueError:
                raise survey.SurveyError(400, "invalid_scope", "Choose one school and one survey period.") from None
            args = (db_path, token, scope["school"][0], scope["period"][0], self.server.privacy_minimum)
            if path == "/api/admin/report":
                return self.send_json(200, admin.report(*args))
            if method == "GET":
                return self.send_json(200, workflow.register(*args))
            if method == "POST":
                return self.send_json(200, workflow.update(*args, self.request_json()))
        self.send_json(404, {"code": "not_found", "message": "This route is unavailable."})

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
        if self.path.startswith("/api/admin/"):
            return self.admin_dispatch(method, hosts[0])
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
            if error.status == 413:
                self.finish_oversized_request()
        except sqlite3.Error:
            message = ("Dashboard storage is unavailable. Run init for this database and try again."
                       if self.path.startswith("/api/admin/")
                       else "Storage is unavailable. Retry the same submission.")
            self.send_json(503, {"code": "storage_unavailable", "message": message})

    def finish_oversized_request(self):
        # A TCP reset can discard the 413 on Windows when request bytes remain unread.
        # Finish sending first, then discard a bounded amount without parsing the body.
        try:
            self.connection.shutdown(socket.SHUT_WR)
            remaining = MAX_BODY + 1
            deadline = time.monotonic() + 0.25
            while remaining and (time_left := deadline - time.monotonic()) > 0:
                self.connection.settimeout(time_left)
                chunk = self.rfile.read1(remaining)
                if not chunk:
                    break
                remaining -= len(chunk)
        except OSError:
            pass

    def do_GET(self):
        self.handle_request("GET")

    def do_POST(self):
        self.handle_request("POST")


class SurveyServer(ThreadingHTTPServer):
    def __init__(self, db_path, port, privacy_minimum=admin.DEFAULT_PRIVACY_MINIMUM):
        self.db_path = db_path
        self.privacy_minimum = privacy_minimum
        self.login_limiter = admin.LoginLimiter()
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
    seed = commands.add_parser("seed-dashboard", help="Add two synthetic schools and dashboard results")
    seed.add_argument("--rehearsal", action="store_true", help="Seed exactly 2,000 accepted submissions in a separate database")
    account = commands.add_parser("admin-user", help="Create or update an administrator's password and school access")
    account.add_argument("username")
    account.add_argument("--school", action="append", required=True, help="School ID, repeat to grant more than one")
    account.add_argument("--role", choices=("staff", "reviewer"), default="staff", help="Role for the listed schools")
    for name, description in (("invite", "Issue one single-use invitation"), ("serve", "Start the loopback HTTP server")):
        command = commands.add_parser(name, help=description)
        command.add_argument("--port", type=int, metavar="PORT", default=PORT)
        if name == "serve":
            command.add_argument("--privacy-minimum", type=int, default=admin.DEFAULT_PRIVACY_MINIMUM,
                                 help="Minimum group size for dashboard statistics (default: %(default)s)")
    args = parser.parse_args()
    if hasattr(args, "port") and not 1 <= args.port <= 65535:
        parser.error("--port must be between 1 and 65535")
    if args.command == "serve" and args.privacy_minimum < 2:
        parser.error("--privacy-minimum must be at least 2")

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
        elif args.command == "seed-dashboard":
            dashboard_demo.seed(args.db, rehearsal=args.rehearsal)
            print("Synthetic dashboard data ready for acacia-demo and baobab-demo.")
        elif args.command == "admin-user":
            if not sys.stdin.isatty():
                raise ValueError("Run admin-user from an interactive terminal to enter a password.")
            password = getpass.getpass("Administrator password (15–128 characters): ")
            if password != getpass.getpass("Repeat password: "):
                raise ValueError("Passwords did not match.")
            admin.configure_account(args.db, args.username, password, args.school, role=args.role)
            print(f"Administrator {args.username} assigned as {args.role} for {', '.join(sorted(set(args.school)))}.")
        else:
            with SurveyServer(args.db, args.port, args.privacy_minimum) as server:
                print(f"Synthetic survey running at http://{HOST}:{args.port}/. Press Ctrl+C to stop.", flush=True)
                print(f"Administrator dashboard at http://{HOST}:{args.port}/admin", flush=True)
                try:
                    server.serve_forever()
                except KeyboardInterrupt:
                    pass
    except (OSError, sqlite3.Error, survey.SurveyError, ValueError, EOFError) as error:
        parser.exit(1, f"{error}\n")


if __name__ == "__main__":
    main()
