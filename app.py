import argparse
import getpass
import json
import socket
import time
import sqlite3
import sys
import warnings
from http.cookies import CookieError, SimpleCookie
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs

import admin
import claude_draft
import dashboard_demo
import rehearsal
import survey
import workflow


HOST = "127.0.0.1"
PORT = 8000
MAX_BODY = 8192
STATIC = {
    "/base.css": ("base.css", "text/css; charset=utf-8"),
    "/ui.js": ("ui.js", "text/javascript; charset=utf-8"),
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


def invalid_json_constant(_value):
    raise ValueError("Invalid JSON constant")


def content_headers(body, content_type):
    return [
        ("Content-Type", content_type),
        ("Content-Length", str(len(body))),
        ("Cache-Control", "no-store"),
        ("Referrer-Policy", "no-referrer"),
        ("X-Content-Type-Options", "nosniff"),
        ("Cross-Origin-Resource-Policy", "same-origin"),
        ("Content-Security-Policy", "default-src 'self'; frame-ancestors 'none'; base-uri 'none'; "
         "form-action 'self'; object-src 'none'"),
    ]


def session_cookie(name, value, path, max_age):
    return f"{name}={value}; Path={path}; Max-Age={max_age}; HttpOnly; SameSite=Strict; Secure"


class ApplicationRoutes:
    @property
    def session_scope(self):
        return self.server.server_port

    @property
    def admin_cookie(self):
        return f"{admin.COOKIE_NAME}_{self.server.server_port}", "/api/admin"

    @property
    def allowed_hosts(self):
        port = self.server.server_port
        return {HOST, f"{HOST}:80"} if port == 80 else {f"{HOST}:{port}"}

    def expected_origin(self, host):
        return f"http://{host}"

    def send_json(self, status, data, headers=()):
        self.send_content(status, json.dumps(data).encode("utf-8"), "application/json; charset=utf-8", headers)

    def send_static(self, filename, content_type):
        self.send_content(200, (survey.ROOT / "web" / filename).read_bytes(), content_type)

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
            return json.loads(body.decode("utf-8"), object_pairs_hook=unique_object, parse_constant=invalid_json_constant)
        except TimeoutError as error:
            raise survey.SurveyError(408, "body_timeout", "The request timed out. Retry the same submission.") from error
        except (ValueError, RecursionError) as error:
            raise survey.SurveyError(400, "invalid_json", "Send valid JSON with each field listed once.") from error

    def cookie_value(self, name):
        headers = self.headers.get_all("Cookie", [])
        if len(headers) != 1:
            return ""
        pairs = [pair for pair in headers[0].split(";") if pair.partition("=")[0].strip() == name]
        if len(pairs) != 1:
            return ""
        cookie = SimpleCookie()
        try:
            cookie.load(pairs[0].strip())
        except CookieError:
            return ""
        entry = cookie.get(name)
        return entry.value if entry else ""

    def check_origin(self, method, host):
        origin = self.headers.get_all("Origin", [])
        fetch_site = self.headers.get_all("Sec-Fetch-Site", [])
        if ((origin or method == "POST") and origin != [self.expected_origin(host)]) or (
            fetch_site and fetch_site != ["same-origin"]
        ):
            raise survey.SurveyError(403, "invalid_origin", "Open the demo at its configured address.")

    def admin_dispatch(self, method, host):
        self.check_origin(method, host)
        path, _, query = self.path.partition("?")
        db_path = self.server.db_path
        cookie_name, cookie_path = self.admin_cookie
        token = admin.browser_credential(self.cookie_value(cookie_name), self.session_scope)
        if method == "POST" and path in ("/api/admin/login", "/api/admin/logout"):
            if path.endswith("/login"):
                self.server.login_limiter.check()
                token = admin.login(db_path, self.request_json(), token, scope=self.session_scope)
                max_age = admin.SESSION_SECONDS
            else:
                admin.logout(db_path, token)
                token, max_age = "", 0
            cookie = session_cookie(cookie_name, token, cookie_path, max_age)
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
                return self.send_json(200, workflow.register(*args, claude_mode=self.server.claude_settings.mode))
            if method == "POST":
                return self.send_json(200, workflow.update(*args, self.request_json(),
                                                           claude_settings=self.server.claude_settings))
        self.send_json(404, {"code": "not_found", "message": "This route is unavailable."})

    def dispatch(self, method):
        hosts = self.headers.get_all("Host", [])
        if len(hosts) != 1 or hosts[0] not in self.allowed_hosts:
            raise survey.SurveyError(400, "invalid_host", "Use the configured demo address.")
        self.route(method, hosts[0])

    def route(self, method, host):
        if method == "GET" and self.path in STATIC:
            return self.send_static(*STATIC[self.path])
        if self.path.startswith("/api/admin/"):
            return self.admin_dispatch(method, host)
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
            message = ("Dashboard storage is unavailable. Check the database and try again."
                       if self.path.startswith("/api/admin/")
                       else "Storage is unavailable. Retry the same submission.")
            self.send_json(503, {"code": "storage_unavailable", "message": message})
        except ConnectionError:
            return
        except Exception:
            self.send_json(500, {"code": "internal_error", "message": "The server could not complete this request."})

    def finish_oversized_request(self):
        pass


class SurveyHandler(ApplicationRoutes, BaseHTTPRequestHandler):
    server_version = "FundED"
    sys_version = ""

    def setup(self):
        self.request.settimeout(10)
        super().setup()

    def log_message(self, _format, *args):
        # Keep invitation credentials and survey data out of HTTP logs.
        pass

    def send_content(self, status, body, content_type, headers=()):
        self.send_response(status)
        for name, value in (*content_headers(body, content_type), *headers):
            self.send_header(name, value)
        self.end_headers()
        if self.command != "HEAD":
            self.wfile.write(body)

    def send_error(self, code, message=None, explain=None):
        # BaseHTTPServer errors can contain request details. Use only known status text.
        self.send_json(code, {"code": "http_error", "message": self.responses.get(code, ("Request failed",))[0]})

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
    def __init__(self, db_path, port, privacy_minimum=admin.DEFAULT_PRIVACY_MINIMUM, *, claude_mode="demo"):
        self.db_path = db_path
        self.privacy_minimum = privacy_minimum
        self.login_limiter = admin.LoginLimiter()
        self.claude_settings = claude_draft.Settings.from_environment(claude_mode)
        super().__init__((HOST, port), SurveyHandler)

    def handle_error(self, request, client_address):
        # A disconnected browser can safely retry without logging any request data.
        pass


def prompt_password(label="Administrator password"):
    if not sys.stdin.isatty():
        raise ValueError("Run this command from an interactive terminal to enter a password.")
    try:
        with warnings.catch_warnings():
            warnings.simplefilter("error", getpass.GetPassWarning)
            password = getpass.getpass(f"{label} (15–128 characters): ")
            if password != getpass.getpass("Repeat password: "):
                raise ValueError("Passwords did not match.")
    except getpass.GetPassWarning:
        raise ValueError("This terminal cannot hide password input. Use an interactive terminal.") from None
    return password


def main():
    parser = argparse.ArgumentParser(description="Run the local synthetic student feedback demo.")
    parser.add_argument("--db", type=Path, default=survey.DEFAULT_DB, help="SQLite database path")
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("init", help="Create the database and seed the demo survey")
    commands.add_parser("check", help="Check database schema, integrity and foreign keys without changing records")
    commands.add_parser("status", help="Print record counts from the local database")
    seed = commands.add_parser("seed-dashboard", help="Add two synthetic schools and dashboard results")
    seed.add_argument("--rehearsal", action="store_true", help="Seed exactly 2,000 accepted submissions in a separate database")
    commands.add_parser("seed-demo", help="Create or refresh a dedicated stakeholder demo database and its two accounts")
    account = commands.add_parser("admin-user", help="Create or update an administrator's password and school access")
    account.add_argument("username")
    account.add_argument("--school", action="append", required=True, help="School ID, repeat to grant more than one")
    account.add_argument("--role", choices=("staff", "reviewer"), default="staff", help="Role for the listed schools")
    for name, description in (
        ("invite", "Issue one single-use invitation"),
        ("invite-demo", "Issue a fresh invite for a dedicated stakeholder demo"),
        ("serve", "Start the loopback HTTP server"),
    ):
        command = commands.add_parser(name, help=description)
        command.add_argument("--port", type=int, metavar="PORT", default=PORT)
        if name == "serve":
            command.add_argument("--privacy-minimum", type=int, default=admin.DEFAULT_PRIVACY_MINIMUM,
                                 help="Minimum group size for dashboard statistics (default: %(default)s)")
            command.add_argument("--claude-mode", choices=("demo", "off", "anthropic"), default="demo",
                                 help="Draft generation mode. Only anthropic mode makes network requests.")
    args = parser.parse_args()
    if hasattr(args, "port") and not 1 <= args.port <= 65535:
        parser.error("--port must be between 1 and 65535")
    if args.command == "serve" and args.privacy_minimum < 2:
        parser.error("--privacy-minimum must be at least 2")

    try:
        if args.command == "init":
            survey.initialize(args.db)
            print(f"Demo database ready at {args.db.resolve()}")
        elif args.command == "seed-demo":
            rehearsal.prepare(args.db, prompt_password("Demo staff password"), prompt_password("Demo reviewer password"))
            print("Synthetic stakeholder demo ready. The accounts are demo-staff and demo-reviewer.")
        elif not args.db.is_file():
            parser.exit(1, "Database unavailable. Run init with the same --db option first.\n")
        elif args.command == "check":
            survey.verify_database(args.db, integrity=True)
            print("Database schema, integrity and foreign keys passed.")
        elif args.command in ("invite", "invite-demo"):
            token = rehearsal.invite(args.db) if args.command == "invite-demo" else survey.issue_invitation(args.db)
            print(f"http://{HOST}:{args.port}/#{token}")
        elif args.command == "status":
            print(json.dumps(survey.counts(args.db), indent=2))
        elif args.command == "seed-dashboard":
            dashboard_demo.seed(args.db, rehearsal=args.rehearsal)
            print("Synthetic dashboard data ready for acacia-demo and baobab-demo.")
        elif args.command == "admin-user":
            password = prompt_password()
            admin.configure_account(args.db, args.username, password, args.school, role=args.role)
            print(f"Administrator {args.username} assigned as {args.role} for {', '.join(sorted(set(args.school)))}.")
        else:
            survey.verify_database(args.db)
            with SurveyServer(args.db, args.port, args.privacy_minimum, claude_mode=args.claude_mode) as server:
                if args.claude_mode == "anthropic" and (
                    not server.claude_settings.api_key or not server.claude_settings.model
                ):
                    print("Claude configuration is incomplete. Manual drafting remains available.", file=sys.stderr)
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
