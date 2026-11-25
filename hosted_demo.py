import argparse
import hashlib
import hmac
import os
import re
import secrets
import sqlite3
import sys
import time
from contextlib import closing
from dataclasses import dataclass, field
from email.message import Message
from http import HTTPStatus
from pathlib import Path
from urllib.parse import quote, urlsplit

import admin
import claude_draft
import rehearsal
import survey
from app import HOST, MAX_BODY, STATIC, ApplicationRoutes, content_headers, session_cookie


GUEST_COOKIE = "__Host-funded-demo"
ADMIN_COOKIE = "__Host-funded-admin"
GUEST_TICKET = re.compile(r"([0-9]{1,12}\.[A-Za-z0-9_-]{32})\.([a-f0-9]{64})")
PUBLIC_HOST = re.compile(r"[a-z0-9](?:[a-z0-9.-]*[a-z0-9])?(?::[0-9]{1,5})?")


@dataclass(frozen=True)
class Settings:
    db_path: Path
    origin: str
    access_password: str = field(repr=False)
    claude_settings: claude_draft.Settings = field(default_factory=claude_draft.Settings, repr=False)

    def __post_init__(self):
        origin = urlsplit(self.origin)
        if (origin.scheme != "https" or not PUBLIC_HOST.fullmatch(origin.netloc)
                or self.origin != f"https://{origin.netloc}" or origin.port in (0, 443)):
            raise ValueError("Configure a canonical HTTPS origin without a path or query.")
        if not re.fullmatch(r"[!-~]{32,128}", self.access_password):
            raise ValueError("Set FUNDED_DEMO_ACCESS_PASSWORD to a generated value of 32–128 printable characters.")

    @classmethod
    def from_environment(cls):
        path = os.environ.get("FUNDED_DB_PATH")
        if not path or not Path(path).is_absolute():
            raise ValueError("Set FUNDED_DB_PATH to an absolute path on the demo data disk.")
        path = Path(path).resolve()
        if os.environ.get("RENDER") == "true" and (path.parent != Path("/var/data") or not path.parent.is_dir()):
            raise ValueError("Attach the persistent disk at /var/data and place the demo database there.")
        origin = os.environ.get("FUNDED_PUBLIC_ORIGIN") or os.environ.get("RENDER_EXTERNAL_URL", "")
        mode = os.environ.get("FUNDED_CLAUDE_MODE", "demo")
        if mode not in ("demo", "anthropic"):
            raise ValueError("Set FUNDED_CLAUDE_MODE to demo or anthropic.")
        provider = claude_draft.Settings.from_environment(mode)
        if mode == "anthropic" and not (provider.api_key and provider.model):
            raise ValueError("Set ANTHROPIC_API_KEY and a Claude model, or use FUNDED_CLAUDE_MODE=demo.")
        return cls(path, origin, os.environ.get("FUNDED_DEMO_ACCESS_PASSWORD", ""), provider)


class HostedDemo:
    def __init__(self, settings):
        survey.verify_database(settings.db_path)
        with closing(survey.connect(settings.db_path)) as db:
            rehearsal.require_demo_database(db)
        self.db_path = settings.db_path
        self.public_origin = settings.origin
        self.public_host = urlsplit(settings.origin).netloc
        self.password_digest = hashlib.sha256(settings.access_password.encode("ascii")).digest()
        self.guest_limiter = admin.LoginLimiter()
        self.login_limiter = admin.LoginLimiter()
        self.privacy_minimum = admin.DEFAULT_PRIVACY_MINIMUM
        self.claude_settings = settings.claude_settings

    def sign_ticket(self, payload):
        return hmac.digest(self.password_digest, f"funded-demo:{self.public_origin}:{payload}".encode("ascii"),
                           "sha256").hex()

    def issue_ticket(self):
        payload = f"{int(time.time()) + admin.SESSION_SECONDS}.{secrets.token_urlsafe(24)}"
        return f"{payload}.{self.sign_ticket(payload)}"

    def accepts_ticket(self, ticket):
        match = GUEST_TICKET.fullmatch(ticket)
        return bool(match and int(match[1].partition(".")[0]) > int(time.time())
                    and hmac.compare_digest(self.sign_ticket(match[1]), match[2]))

    def __call__(self, environ, start_response):
        request = HostedRequest(self, environ, start_response)
        request.handle_request(environ["REQUEST_METHOD"])
        return [request.body]


class HostedRequest(ApplicationRoutes):
    def __init__(self, server, environ, start_response):
        self.server = server
        self.start_response = start_response
        self.headers = Message()
        for name, value in environ.items():
            if name.startswith("HTTP_"):
                self.headers[name[5:].replace("_", "-")] = value
        for name in ("CONTENT_TYPE", "CONTENT_LENGTH"):
            if environ.get(name):
                self.headers[name.replace("_", "-")] = environ[name]
        self.rfile = environ["wsgi.input"]
        query = environ.get("QUERY_STRING", "")
        # Keep the decoded WSGI path separate from the raw query string.
        self.path = quote(environ.get("PATH_INFO") or "/", safe="/") + (f"?{query}" if query else "")

    @property
    def allowed_hosts(self):
        return {self.server.public_host}

    @property
    def session_scope(self):
        return self.server.public_origin

    @property
    def admin_cookie(self):
        return ADMIN_COOKIE, "/"

    def expected_origin(self, host):
        return self.server.public_origin

    def send_content(self, status, body, content_type, headers=()):
        security = [("Strict-Transport-Security", "max-age=31536000"), ("X-Robots-Tag", "noindex, nofollow")]
        self.start_response(f"{status} {HTTPStatus(status).phrase}",
                            [*content_headers(body, content_type), *security, *headers])
        self.body = body

    def unlock(self, host):
        self.check_origin("POST", host)
        self.server.guest_limiter.check()
        payload = self.request_json()
        password = payload.get("password") if isinstance(payload, dict) and set(payload) == {"password"} else None
        supplied = hashlib.sha256(password.encode("ascii")).digest() if isinstance(password, str) and re.fullmatch(
            r"[!-~]{32,128}", password,
        ) else bytes(32)
        if not hmac.compare_digest(self.server.password_digest, supplied):
            raise survey.SurveyError(401, "invalid_demo_password", "The demonstration access password is incorrect.")
        ticket = session_cookie(GUEST_COOKIE, self.server.issue_ticket(), "/", admin.SESSION_SECONDS)
        return self.send_json(200, {}, (("Set-Cookie", ticket),))

    def route(self, method, host):
        if method == "GET" and self.path == "/healthz":
            with closing(survey.connect(self.server.db_path)) as db:
                if not db.execute("SELECT 1 FROM stakeholder_demo WHERE id = 1").fetchone():
                    raise survey.SurveyError(503, "unavailable", "Demo is unavailable.")
            return self.send_json(200, {"status": "ok"})
        if method == "POST" and self.path == "/demo-access":
            return self.unlock(host)
        if method == "GET" and self.path == "/demo-access.js":
            return self.send_static("demo-access.js", "text/javascript; charset=utf-8")
        if method == "GET" and self.path == "/base.css":
            return self.send_static(*STATIC[self.path])
        if not self.server.accepts_ticket(self.cookie_value(GUEST_COOKIE)):
            if method == "GET" and self.path in ("/", "/admin", "/admin/"):
                return self.send_static("demo-access.html", "text/html; charset=utf-8")
            raise survey.SurveyError(401, "demo_access_required", "Unlock the synthetic demonstration first.")
        if method in ("GET", "POST") and self.path in ("/api/survey", "/api/responses"):
            self.check_origin(method, host)
        return super().route(method, host)


def main():
    parser = argparse.ArgumentParser(description="Operate the password-gated synthetic stakeholder demo.")
    parser.add_argument("command", choices=("serve", "invite"))
    args = parser.parse_args()
    try:
        settings = Settings.from_environment()
        if args.command == "invite":
            print(f"{settings.origin}/#{rehearsal.invite(settings.db_path)}")
            return
        from waitress import serve
        staff = os.environ.get("FUNDED_DEMO_STAFF_PASSWORD", "")
        reviewer = os.environ.get("FUNDED_DEMO_REVIEWER_PASSWORD", "")
        if settings.access_password in (staff, reviewer):
            raise ValueError("Use distinct access, staff and reviewer passwords.")
        rehearsal.prepare(settings.db_path, staff, reviewer)
        local = os.environ.get("RENDER") != "true"
        serve(HostedDemo(settings), host=HOST if local else "0.0.0.0", port=int(os.environ.get("PORT", "10000")),
              threads=4, max_request_header_size=16384, max_request_body_size=MAX_BODY,
              channel_timeout=30, clear_untrusted_proxy_headers=True, ident="FundED")
    except (OSError, sqlite3.Error, survey.SurveyError, ValueError) as error:
        parser.exit(1, f"{error}\n")
    except ImportError:
        parser.exit(1, "Install requirements-hosted.txt to run the hosted demo server.\n")


if __name__ == "__main__":
    main()
