import io
import json
import secrets
import time
import unittest
import uuid
from contextlib import closing
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch
from urllib.parse import urlencode, urlsplit
from wsgiref.util import setup_testing_defaults
from wsgiref.validate import validator

import admin
import claude_draft
import hosted_demo
import rehearsal
import survey
from questionnaire import ASSENT_VERSION, VERSION


ORIGIN = "https://funded-demo.example"
HOST = "funded-demo.example"


class HostedRehearsalTests(unittest.TestCase):
    def setUp(self):
        folder = self.enterContext(TemporaryDirectory())
        self.path = Path(folder) / "hosted.sqlite3"
        self.staff, self.reviewer, self.guest = (secrets.token_urlsafe(32) for _ in range(3))
        rehearsal.prepare(self.path, self.staff, self.reviewer)
        self.settings = hosted_demo.Settings(self.path, ORIGIN, self.guest)
        self.application = validator(hosted_demo.HostedDemo(self.settings))

    def request(self, method, url, *, cookies=(), payload=None, put_headers=None, application=None):
        target = urlsplit(url)
        env = {}
        setup_testing_defaults(env)
        body = json.dumps(payload).encode() if payload is not None else b""
        env.update(REQUEST_METHOD=method, PATH_INFO=target.path, QUERY_STRING=target.query, HTTP_HOST=HOST,
                   CONTENT_TYPE="application/json" if payload is not None else "", CONTENT_LENGTH=str(len(body)),
                   HTTP_COOKIE="; ".join(cookies))
        env["wsgi.input"] = io.BytesIO(body)
        # The TLS edge forwards ordinary HTTP internally.
        env["wsgi.url_scheme"] = "http"
        if method == "POST":
            env["HTTP_ORIGIN"] = ORIGIN
        env.update(put_headers or {})
        result = []

        def start_response(status, headers, exc_info=None):
            result.extend([int(status.split(" ", 1)[0]), dict(headers)])

        chunks = (application or self.application)(env, start_response)
        try:
            content = b"".join(chunks).decode("utf-8")
        finally:
            chunks.close()
        status, headers = result
        if headers["Content-Type"].startswith("application/json"):
            content = json.loads(content)
        return status, content, headers

    def unlock(self):
        status, _, headers = self.request("POST", "/demo-access", payload={"password": self.guest})
        self.assertEqual(status, 200)
        return headers["Set-Cookie"].split(";", 1)[0]

    def login(self, guest, username, password):
        status, _, headers = self.request("POST", "/api/admin/login", cookies=(guest,),
                                          payload={"username": username, "password": password})
        self.assertEqual(status, 200)
        for item in ("__Host-funded-admin=", "Path=/", "Secure", "HttpOnly", "SameSite=Strict"):
            self.assertIn(item, headers["Set-Cookie"])
        return guest, headers["Set-Cookie"].split(";", 1)[0]

    def test_hosted_access_gate_origin_rotation_and_offline_mode(self):
        status, page, headers = self.request("GET", "/admin")
        self.assertEqual(status, 200)
        self.assertIn("Private synthetic demo", page)
        self.assertIn("noindex", headers["X-Robots-Tag"])
        self.assertIn("max-age=", headers["Strict-Transport-Security"])
        self.assertEqual(self.request("GET", "/healthz")[:2], (200, {"status": "ok"}))
        self.assertEqual(self.request("GET", "/api/admin/schools")[0], 401)
        self.assertEqual(self.request("POST", "/api/responses", payload={})[1]["code"], "demo_access_required")
        self.assertEqual(self.request("GET", "/admin", put_headers={"HTTP_HOST": "other.example"})[0], 400)
        self.assertEqual(self.request("POST", "/demo-access", payload={"password": self.guest},
                                      put_headers={"HTTP_ORIGIN": "http://funded-demo.example"})[0], 403)
        self.assertEqual(self.request("POST", "/demo-access", payload={"password": "incorrect"})[0], 401)
        guest = self.unlock()
        self.assertTrue(guest.startswith("__Host-funded-demo="))
        tampered = guest[:-1] + ("0" if guest[-1] != "0" else "1")
        self.assertEqual(self.request("GET", "/api/admin/schools", cookies=(tampered,))[1]["code"], "demo_access_required")
        with patch("hosted_demo.time.time", return_value=time.time() + admin.SESSION_SECONDS + 1):
            self.assertEqual(self.request("GET", "/api/admin/schools", cookies=(guest,))[1]["code"], "demo_access_required")
        changed = validator(hosted_demo.HostedDemo(hosted_demo.Settings(self.path, ORIGIN, secrets.token_urlsafe(32))))
        self.assertEqual(self.request("GET", "/api/admin/schools", cookies=(guest,), application=changed)[0], 401)
        self.assertIn("Administrator dashboard", self.request("GET", "/admin", cookies=(guest,))[1])
        self.assertEqual(self.request("GET", "/api/admin/schools", cookies=(guest,))[1]["code"], "sign_in_required")
        staff = self.login(guest, rehearsal.STAFF, self.staff)
        self.assertEqual(self.request("GET", "/api/admin/schools", cookies=staff[1:])[1]["code"], "demo_access_required")
        self.assertEqual(self.request("GET", "/api/admin/schools", cookies=staff,
                                      put_headers={"HTTP_SEC_FETCH_SITE": "same-site"})[0], 403)

    def test_hosted_claude_requires_explicit_server_opt_in(self):
        env = {"FUNDED_DB_PATH": str(self.path), "RENDER_EXTERNAL_URL": ORIGIN,
               "FUNDED_DEMO_ACCESS_PASSWORD": self.guest}
        provider_key = secrets.token_urlsafe(32)
        with patch.dict("os.environ", {**env, "ANTHROPIC_API_KEY": provider_key}, clear=True):
            settings = hosted_demo.Settings.from_environment()
            self.assertEqual(settings.claude_settings.mode, "demo")
            self.assertEqual(settings.claude_settings.api_key, "")
        with patch.dict("os.environ", {**env, "FUNDED_CLAUDE_MODE": "anthropic"}, clear=True):
            with self.assertRaisesRegex(ValueError, "ANTHROPIC_API_KEY"):
                hosted_demo.Settings.from_environment()
        with patch.dict("os.environ", {**env, "FUNDED_CLAUDE_MODE": "typo"}, clear=True):
            with self.assertRaisesRegex(ValueError, "FUNDED_CLAUDE_MODE"):
                hosted_demo.Settings.from_environment()
        with patch.dict("os.environ", {**env, "FUNDED_CLAUDE_MODE": "anthropic",
                                       "ANTHROPIC_API_KEY": provider_key}, clear=True):
            settings = hosted_demo.Settings.from_environment()
        self.assertNotIn(provider_key, repr(settings))
        self.application = validator(hosted_demo.HostedDemo(settings))
        guest = self.unlock()
        staff = self.login(guest, rehearsal.STAFF, self.staff)
        reviewer = self.login(guest, rehearsal.REVIEWER, self.reviewer)
        acacia = f"/api/admin/workflow?school={rehearsal.ACACIA}&period={rehearsal.PERIOD}"
        small = f"/api/admin/workflow?school={rehearsal.BAOBAB}&period={rehearsal.BAOBAB}-pilot"
        interactive = f"/api/admin/workflow?school={survey.SCHOOL_ID}&period={survey.WINDOW_ID}"
        payload = {"operation": "draft_claude", "finding_id": "Q01"}

        with patch("claude_draft.anthropic_response") as provider:
            self.assertEqual(self.request("POST", acacia, cookies=reviewer, payload=payload)[0], 403)
            self.assertEqual(self.request("POST", small, cookies=staff, payload=payload)[0], 404)
            self.assertEqual(self.request("POST", interactive, cookies=staff, payload=payload)[0], 403)
            provider.assert_not_called()
            provider.side_effect = lambda _, package, __: claude_draft.demo_response(package)
            status, draft, _ = self.request("POST", acacia, cookies=staff, payload=payload)
            provider.assert_called_once()

        self.assertEqual(status, 200)
        provider_settings, package, _ = provider.call_args.args
        self.assertEqual(provider_settings.api_key, provider_key)
        self.assertEqual(set(package), {"analysis_id", "questionnaire_version", "evidence", "limitations",
                                        "owner_roles", "horizons"})
        self.assertEqual({entry["question_code"] for entry in package["evidence"]}, {"Q01"})
        for entry in package["evidence"]:
            self.assertEqual(set(entry), {"id", "question_code", "period", "question", "category", "numerator",
                                          "denominator", "display_value"})
            self.assertTrue(entry["numerator"] == 0 or entry["numerator"] >= admin.DEFAULT_PRIVACY_MINIMUM)
        self.assertNotIn("Acacia", json.dumps(package))
        page = self.request("GET", acacia, cookies=staff)[1]
        self.assertEqual(page["claude_mode"], "anthropic")
        record = next(report for report in page["reports"] if report["id"] == draft["id"])
        self.assertEqual(record["generated"]["mode"], "anthropic")
        self.assertIsNone(record["approved_by"])
        self.assertNotIn(provider_key, json.dumps(page))

    def test_seed_restarts_and_do_not_open_unmarked_or_other_school_database(self):
        before = survey.counts(self.path)
        guest = self.unlock()
        staff = self.login(guest, rehearsal.STAFF, self.staff)
        scope = urlencode({"school": rehearsal.ACACIA, "period": rehearsal.PERIOD})
        route = f"/api/admin/workflow?{scope}"
        first = self.request("GET", route, cookies=staff)[1]["reports"]
        self.assertEqual(len(first), 1)
        self.assertEqual(first[0]["action"]["history"][-1]["state"], "verified")
        self.assertTrue(first[0]["action"]["student_update"]["approved"])
        rehearsal.prepare(self.path, self.staff, self.reviewer)
        self.assertEqual(survey.counts(self.path), before)
        self.assertEqual(self.request("GET", route, cookies=staff)[1]["reports"], first)
        other = self.path.with_name("other.sqlite3")
        survey.initialize(other)
        with self.assertRaisesRegex(ValueError, "separate database"):
            rehearsal.prepare(other, self.staff, self.reviewer)
        with self.assertRaisesRegex(ValueError, "separate database"):
            hosted_demo.HostedDemo(hosted_demo.Settings(other, ORIGIN, self.guest))
        with closing(survey.connect(self.path)) as db:
            db.execute("INSERT INTO schools VALUES ('not-demo', 'Outside the demo', 1)")
        with self.assertRaisesRegex(ValueError, "non-demo school"):
            hosted_demo.HostedDemo(self.settings)

    def test_invitation_rehearsal_uses_new_window_once_previous_one_closes(self):
        with closing(survey.connect(self.path)) as db:
            db.execute("UPDATE survey_windows SET status = 'closed' WHERE id = ?", (survey.WINDOW_ID,))
        first, second = rehearsal.invite(self.path), rehearsal.invite(self.path)
        self.assertNotEqual(first, second)
        with closing(survey.connect(self.path)) as db:
            windows = [tuple(row) for row in db.execute(
                "SELECT id, status FROM survey_windows WHERE school_id = ? ORDER BY id", (survey.SCHOOL_ID,))]
            self.assertEqual(windows[0], (survey.WINDOW_ID, "closed"))
            self.assertEqual(len(windows), 2)
            self.assertTrue(windows[1][0].startswith(f"{survey.WINDOW_ID}-"))
            self.assertEqual(db.execute("SELECT count(*) FROM invitations WHERE window_id = ?", (windows[1][0],)).fetchone()[0], 2)

    def test_complete_synthetic_submission_to_approved_student_update(self):
        # Build a known synthetic cohort in the open rehearsal period. This test can
        # explicitly attest to its fixture answers. Visitor-entered answers are never
        # marked as eligible for AI in the deployed demo.
        admin.configure_account(self.path, rehearsal.REVIEWER, self.reviewer, [survey.SCHOOL_ID], role="reviewer")
        response_body = {"version": VERSION, "assent_version": ASSENT_VERSION, "assent": True, "answers": {"Q01": 5}}
        for index in range(19):
            survey.submit(self.path, rehearsal.invite(self.path), str(uuid.uuid4()), {
                **response_body, "answers": {"Q01": 3 if index < 10 else 5},
            })
        guest = self.unlock()
        token = rehearsal.invite(self.path)
        bearer = {"HTTP_AUTHORIZATION": f"Bearer {token}"}
        form = self.request("GET", "/api/survey", cookies=(guest,), put_headers=bearer)
        self.assertEqual((form[0], form[1]["version"]), (200, VERSION))
        headers = {**bearer, "HTTP_IDEMPOTENCY_KEY": str(uuid.uuid4())}
        status, receipt, _ = self.request("POST", "/api/responses", cookies=(guest,), payload=response_body, put_headers=headers)
        self.assertEqual(status, 201)
        self.assertIn("receipt", receipt)
        self.assertEqual(self.request("POST", "/api/responses", cookies=(guest,), payload=response_body,
                                      put_headers={**headers, "HTTP_IDEMPOTENCY_KEY": str(uuid.uuid4())})[0], 409)
        staff = self.login(guest, rehearsal.STAFF, self.staff)
        reviewer = self.login(guest, rehearsal.REVIEWER, self.reviewer)
        scope = urlencode({"school": survey.SCHOOL_ID, "period": survey.WINDOW_ID})
        aggregates = f"/api/admin/report?{scope}"
        workflow = f"/api/admin/workflow?{scope}"
        self.assertIsNone(self.request("GET", aggregates, cookies=staff)[1]["total_submissions"])
        with closing(survey.connect(self.path)) as db, db:
            db.execute("BEGIN IMMEDIATE")
            db.execute("UPDATE survey_windows SET status = 'closed' WHERE id = ?", (survey.WINDOW_ID,))
            db.execute("INSERT INTO synthetic_dashboard_submissions SELECT id FROM submissions WHERE window_id = ?", (survey.WINDOW_ID,))
        report = self.request("GET", aggregates, cookies=staff)[1]
        self.assertEqual(report["total_submissions"], 20)
        self.assertEqual([item["count"] for item in report["questions"][0]["distribution"]], [0, 10, 10])

        def mutate(cookies, operation, **fields):
            return self.request("POST", workflow, cookies=cookies, payload={"operation": operation, **fields})[:2]

        with patch("claude_draft.anthropic_response") as provider:
            status, result = mutate(staff, "draft_claude", finding_id="Q01")
            provider.assert_not_called()
        self.assertEqual(status, 200)
        report_id = result["id"]
        self.assertEqual(mutate(staff, "approve", report_id=report_id)[0], 403)
        self.assertEqual(mutate(reviewer, "approve", report_id=report_id)[0], 200)
        status, action = mutate(staff, "create_action", report_id=report_id, finding_id="Q01",
                                agreed_action="Trial a class check-in.", owner=rehearsal.STAFF, due_date="2027-01-15")
        self.assertEqual(status, 200)
        fields = {"report_id": report_id, "action_id": action["id"]}
        for state in ("in_progress", "completed"):
            self.assertEqual(mutate(staff, "change_action", **fields, state=state, note="Synthetic checklist.")[0], 200)
        self.assertEqual(mutate(reviewer, "change_action", **fields, state="verified", note="Checklist verified.")[0], 200)
        self.assertEqual(mutate(staff, "draft_update", **fields, what_students_raised="Students wanted time for questions.",
                                what_school_did="Teachers added a question check-in.", next_update_date="2027-01-22")[0], 200)
        self.assertEqual(mutate(staff, "copy_update", **fields, revision=1)[0], 409)
        self.assertEqual(mutate(reviewer, "approve_update", **fields, revision=1)[0], 200)
        self.assertIn("Teachers added a question check-in.",
                      mutate(staff, "copy_update", **fields, revision=1)[1]["text"])
        record = self.request("GET", workflow, cookies=staff)[1]["reports"][0]
        self.assertEqual(record["generated"]["mode"], "demo")
        self.assertEqual(record["approved_by"], rehearsal.REVIEWER)
        self.assertTrue(record["action"]["student_update"]["approved"])
