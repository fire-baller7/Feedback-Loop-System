import json
import secrets
import time
import unittest
import uuid
from contextlib import closing
from http.client import HTTPConnection
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Thread
from unittest.mock import patch
from urllib.parse import urlencode

import admin
import claude_draft
import dashboard_demo
import survey
from app import HOST, SurveyServer
from questionnaire import ASSENT_VERSION, VERSION


ACACIA, BAOBAB = [school[0] for school in dashboard_demo.DEMO_SCHOOLS]
PASSWORD = secrets.token_urlsafe(24)


class AdministratorDashboardTests(unittest.TestCase):
    def setUp(self):
        directory = self.enterContext(TemporaryDirectory())
        self.path = Path(directory) / "dashboard.sqlite3"
        survey.initialize(self.path)
        dashboard_demo.seed(self.path)
        admin.configure_account(self.path, "acacia-admin", PASSWORD, [ACACIA])
        self.server = self.enterContext(SurveyServer(self.path, 0))
        worker = Thread(target=self.server.serve_forever, kwargs={"poll_interval": 0.02}, daemon=True)
        worker.start()
        self.addCleanup(worker.join)
        self.addCleanup(self.server.shutdown)
        self.origin = f"http://{HOST}:{self.server.server_port}"

    def request(self, method, route, *, cookie=None, payload=None, origin=None, headers=None):
        headers = dict(headers or {})
        if cookie:
            headers["Cookie"] = cookie
        if origin is not None:
            headers["Origin"] = origin
        body = None
        if payload is not None:
            headers["Content-Type"] = "application/json"
            body = json.dumps(payload)
        with closing(HTTPConnection(HOST, self.server.server_port, timeout=10)) as client:
            client.request(method, route, body=body, headers=headers)
            response = client.getresponse()
            body = response.read()
            if response.headers.get_content_type() == "application/json":
                body = json.loads(body)
            return response.status, body, response.headers

    def login(self, username="acacia-admin", password=PASSWORD, **kwargs):
        return self.request("POST", "/api/admin/login", origin=self.origin, **kwargs,
                            payload={"username": username, "password": password})

    def sign_in(self, username="acacia-admin", **kwargs):
        status, data, headers = self.login(username, **kwargs)
        self.assertEqual(status, 200)
        self.assertEqual(data, {})
        return headers["Set-Cookie"].partition(";")[0]

    def report(self, cookie, school=ACACIA, period=None):
        query = urlencode({"school": school, "period": period or f"{school}-pilot"})
        return self.request("GET", f"/api/admin/report?{query}", cookie=cookie)[:2]

    def workflow(self, cookie, payload=None, *, school=ACACIA, period=None, origin=None):
        query = urlencode({"school": school, "period": period or f"{school}-pilot"})
        method = "POST" if payload is not None else "GET"
        return self.request(method, f"/api/admin/workflow?{query}", cookie=cookie, payload=payload,
                            origin=self.origin if origin is None else origin)[:2]

    def workflow_account(self, username, school=ACACIA, role="reviewer"):
        admin.configure_account(self.path, username, PASSWORD, [school], role=role)
        return self.sign_in(username)

    def test_demo_claude_draft_uses_frozen_evidence_and_requires_human_approval(self):
        staff = self.sign_in()
        reviewer = self.workflow_account("evidence-reviewer")
        self.assertEqual(self.workflow(staff)[1]["claude_mode"], "demo")
        self.assertEqual(self.workflow(reviewer)[1]["claude_mode"], "off")
        with patch("claude_draft.anthropic_response") as provider:
            status, result = self.workflow(staff, {"operation": "draft_claude", "finding_id": "Q01"})
            provider.assert_not_called()
        self.assertEqual(status, 200)
        report_id = result["id"]
        draft = self.workflow(reviewer)[1]["reports"][0]
        self.assertEqual(draft["id"], report_id)
        self.assertIsNone(draft["approved_by"])
        generated = draft["generated"]
        self.assertEqual((generated["mode"], generated["contract"]), ("demo", "feedback-report-v2"))
        self.assertEqual(generated["draft"]["summary"]["evidence_refs"], ["M002"])
        self.assertEqual([(m["numerator"], m["denominator"], m["display_value"]) for m in generated["evidence"]],
                         [(0, 20, "0.0%"), (10, 20, "50.0%"), (10, 20, "50.0%")])
        approve = {"operation": "approve", "report_id": report_id}
        self.assertEqual(self.workflow(staff, approve)[0], 403)
        self.assertEqual(self.workflow(reviewer, approve)[0], 200)
        self.assertEqual(self.workflow(reviewer)[1]["reports"][0]["generated"], generated)
        with closing(survey.connect(self.path)) as db:
            run = db.execute("SELECT id, outcome, input_json FROM report_generation_runs").fetchone()
            self.assertEqual((run["id"], run["outcome"]), (report_id, "accepted"))
            for excluded in ("Acacia", "acacia-demo", "acacia-admin", "Q02", "comment", "safeguarding"):
                self.assertNotIn(excluded, run["input_json"])

    def test_claude_rejects_unauthorised_suppressed_and_mixed_periods_before_provider(self):
        staff = self.sign_in()
        reviewer = self.workflow_account("evidence-reviewer")
        outsider = self.workflow_account("outside-staff", BAOBAB, role="staff")
        draft = {"operation": "draft_claude", "finding_id": "Q01"}
        with patch("claude_draft.generate") as generate:
            self.assertEqual(self.workflow(None, draft)[0], 401)
            self.assertEqual(self.workflow(reviewer, draft)[0], 403)
            self.assertEqual(self.workflow(outsider, draft)[0], 404)
            self.assertEqual(self.workflow(outsider, draft, school=BAOBAB)[0], 404)
            self.assertEqual(self.workflow(staff, {**draft, "finding_id": "Q02"})[0], 404)
            self.assertEqual(self.workflow(staff, {**draft, "comments": "Injected input"})[0], 422)
            self.server.claude_settings = claude_draft.Settings("off")
            self.assertEqual(self.workflow(staff, draft)[0], 403)
            self.server.claude_settings = claude_draft.Settings()
            with closing(survey.connect(self.path)) as db:
                db.execute("""DELETE FROM synthetic_dashboard_submissions WHERE submission_id =
                           (SELECT id FROM submissions WHERE window_id = ? LIMIT 1)""", (f"{ACACIA}-pilot",))
            self.assertEqual(self.workflow(staff)[1]["claude_mode"], "off")
            self.assertEqual(self.workflow(staff, draft)[0], 403)
            self.assertEqual(self.workflow(staff, {**draft, "operation": "draft"})[0], 200)
            generate.assert_not_called()

    def test_failed_generation_preserves_manual_drafting_without_storing_failed_text(self):
        staff = self.sign_in()
        self.server.claude_settings = claude_draft.Settings("anthropic", "test-model", "test-key")
        draft = {"operation": "draft_claude", "finding_id": "Q01"}

        def invented(_settings, package, _retry):
            response = json.loads(claude_draft.demo_response(package))
            response["summary"]["evidence_refs"] = ["M999"]
            return json.dumps(response)

        with patch("claude_draft.anthropic_response", side_effect=invented) as provider:
            status, result = self.workflow(staff, draft)
            self.assertEqual((status, result["code"]), (502, "generation_failed"))
            provider.assert_called_once()
        self.assertEqual(self.workflow(staff)[1]["reports"], [])
        with closing(survey.connect(self.path)) as db:
            row = db.execute("SELECT outcome, report_id, input_json, draft_json FROM report_generation_runs").fetchone()
            self.assertEqual(tuple(row), ("unknown_evidence", None, None, None))
        self.assertEqual(self.workflow(staff, {**draft, "operation": "draft"})[0], 200)

    def test_approved_finding_tracks_one_action_to_independent_verification(self):
        staff = self.sign_in()
        reviewer = self.workflow_account("reviewer")
        draft = {"operation": "draft", "finding_id": "Q01"}
        self.assertEqual(self.workflow(reviewer, draft)[0], 403)
        status, result = self.workflow(staff, draft)
        self.assertEqual(status, 200)
        report_id = result["id"]
        new_action = {
            "operation": "create_action", "report_id": report_id, "finding_id": "Q01",
            "owner": "acacia-admin", "due_date": "2027-01-15", "agreed_action": "Trial a new lesson check-in.",
        }
        self.assertEqual(self.workflow(staff, new_action)[0], 409)
        approve = {"operation": "approve", "report_id": report_id}
        self.assertEqual(self.workflow(staff, approve)[0], 403)
        self.assertEqual(self.workflow(reviewer, approve)[0], 200)
        self.assertEqual(self.workflow(reviewer, approve)[0], 409)
        self.assertEqual(self.workflow(staff, {**new_action, "finding_id": "Q04"})[0], 404)
        self.assertEqual(self.workflow(staff, {**new_action, "due_date": "2027-02-30"})[0], 422)
        self.assertEqual(self.workflow(staff, {**new_action, "owner": "reviewer"})[0], 422)
        status, result = self.workflow(staff, new_action)
        self.assertEqual(status, 200)
        self.assertEqual(self.workflow(staff, new_action)[0], 409)
        update = {"operation": "change_action", "report_id": report_id, "action_id": result["id"]}
        self.assertEqual(self.workflow(reviewer, {**update, "state": "verified", "note": "Too early"})[0], 409)
        self.assertEqual(self.workflow(staff, {**update, "state": "completed", "note": "Skipped a step"})[0], 409)
        self.assertEqual(self.workflow(reviewer, {**update, "state": "in_progress", "note": "Wrong role"})[0], 403)
        self.assertEqual(self.workflow(staff, {**update, "state": "in_progress", "note": "Trial started"})[0], 200)
        self.assertEqual(self.workflow(staff, {**update, "state": "completed", "note": ""})[0], 422)
        self.assertEqual(self.workflow(staff, {**update, "state": "completed", "note": "Trial checklist filed"})[0], 200)
        verify = {**update, "state": "verified", "note": "Checked the trial checklist"}
        self.assertEqual(self.workflow(staff, verify)[0], 403)
        self.assertEqual(self.workflow(reviewer, verify)[0], 200)
        self.assertEqual(self.workflow(reviewer, verify)[0], 409)
        second = self.workflow(staff, draft)[1]["id"]
        self.assertNotEqual(second, report_id)
        reports = {row["id"]: row for row in self.workflow(staff)[1]["reports"]}
        action = reports[report_id]["action"]
        self.assertEqual((reports[report_id]["finding"]["id"], reports[report_id]["approved_by"]), ("Q01", "reviewer"))
        self.assertEqual((action["owner"], action["due_date"]), ("acacia-admin", "2027-01-15"))
        self.assertEqual([event["state"] for event in action["history"]], ["agreed", "in_progress", "completed", "verified"])
        self.assertEqual(action["history"][-2]["note"], "Trial checklist filed")
        self.assertEqual(action["history"][-1]["actor"], "reviewer")
        self.assertIsNone(reports[second]["action"])

    def test_workflow_respects_school_permissions_and_privacy(self):
        staff = self.sign_in()
        outsider = self.workflow_account("baobab-reviewer", BAOBAB)
        draft = {"operation": "draft", "finding_id": "Q01"}
        self.assertEqual(self.workflow(None)[0], 401)
        self.assertEqual(self.workflow(staff, draft, origin="https://example.com")[0], 403)
        with closing(survey.connect(self.path)) as db:
            period = f"{ACACIA}-pilot"
            closes_at = db.execute("SELECT closes_at FROM survey_windows WHERE id = ?", (period,)).fetchone()[0]
            db.execute("UPDATE survey_windows SET status = 'open', closes_at = ? WHERE id = ?",
                       (int(time.time()) + 3600, period))
            self.assertFalse(self.workflow(staff)[1]["closed"])
            self.assertEqual(self.workflow(staff, draft)[0], 409)
            db.execute("UPDATE survey_windows SET closes_at = ? WHERE id = ?", (closes_at, period))
            self.assertTrue(self.workflow(staff)[1]["closed"])
        self.assertEqual(self.workflow(staff, {**draft, "finding_id": "Q02"})[0], 404)
        self.assertEqual(self.workflow(staff, {**draft, "finding_id": "Q03"})[0], 404)
        report_id = self.workflow(staff, draft)[1]["id"]
        approve = {"operation": "approve", "report_id": report_id}
        self.assertEqual(self.workflow(outsider)[0], 404)
        self.assertEqual(self.workflow(outsider, approve)[0], 404)
        self.assertEqual(self.workflow(outsider, approve, school=BAOBAB)[0], 404)
        self.assertEqual(self.workflow(outsider, {"operation": "change_action", "report_id": report_id})[0], 404)
        self.assertEqual(self.workflow(outsider, school=BAOBAB)[1]["reports"], [])
        self.server.privacy_minimum = 11
        self.assertEqual(self.workflow(staff)[1]["reports"], [])
        self.assertEqual(self.workflow(staff, approve)[0], 404)

    def test_student_update_preview_approval_copy_and_school_isolation(self):
        staff = self.sign_in()
        reviewer = self.workflow_account("acacia-reviewer")
        outsider = self.workflow_account("baobab-staff", BAOBAB, role="staff")
        foreign_reviewer = self.workflow_account("baobab-reviewer", BAOBAB)
        report_id = self.workflow(staff, {"operation": "draft", "finding_id": "Q01"})[1]["id"]
        self.assertEqual(self.workflow(reviewer, {"operation": "approve", "report_id": report_id})[0], 200)
        internal_action = "Use the evidence in the internal operations packet."
        status, action = self.workflow(staff, {
            "operation": "create_action", "report_id": report_id, "finding_id": "Q01", "owner": "acacia-admin",
            "agreed_action": internal_action, "due_date": "2027-01-15",
        })
        self.assertEqual(status, 200)
        scope = {"report_id": report_id, "action_id": action["id"]}
        draft = {
            **scope, "operation": "draft_update",
            "what_students_raised": "Students asked for more time for questions in lessons.",
            "what_school_did": "Teachers added a short question time before the end of lessons.",
            "next_update_date": "2027-01-22",
        }
        self.assertEqual(self.workflow(staff, draft)[0], 409)
        notes = ["Raw comment: synthetic example", "Student Example Person, hidden count 3, safeguarding case DEMO-A"]
        for state, note in zip(("in_progress", "completed"), notes):
            self.assertEqual(self.workflow(staff, {**scope, "operation": "change_action", "state": state, "note": note})[0], 200)
        self.assertEqual(self.workflow(staff, draft)[0], 409)
        self.assertEqual(self.workflow(reviewer, {
            **scope, "operation": "change_action", "state": "verified", "note": "Checked internal evidence",
        })[0], 200)

        def current_update(cookie):
            status, data = self.workflow(cookie)
            self.assertEqual(status, 200)
            version = next(row for row in data["reports"] if row["id"] == report_id)
            return version["action"]["student_update"]

        self.assertIsNone(current_update(staff))
        self.assertEqual(self.workflow(reviewer, draft)[0], 403)
        for bad in ({**draft, "next_update_date": "2027-02-30"},
                    {**draft, "what_students_raised": " "}, {**draft, "raw_comment": notes[0]},
                    {**draft, "what_students_raised": "Only 3 students raised the issue."},
                    {**draft, "what_students_raised": "Two students raised the issue."},
                    {**draft, "what_school_did": "Contact staff@example.test."}):
            self.assertEqual(self.workflow(staff, bad)[0], 422)
        self.assertIsNone(current_update(staff))
        self.assertEqual(self.workflow(staff, draft), (200, {"revision": 1}))
        self.assertEqual(self.workflow(staff, draft)[0], 409)
        preview = current_update(reviewer)
        self.assertFalse(preview["approved"])
        expected = ("What students raised\nStudents asked for more time for questions in lessons.\n\n"
                    "What the school did\nTeachers added a short question time before the end of lessons.\n\n"
                    "When we’ll share another update\n22 January 2027")
        self.assertEqual(preview["preview"], expected)
        for internal in (internal_action, *notes, "Checked internal evidence", "valid ratings", "acacia-admin"):
            self.assertNotIn(internal, preview["preview"])

        approve = {**scope, "operation": "approve_update", "revision": 1}
        copy = {**approve, "operation": "copy_update"}
        edit = {**draft, "operation": "edit_update", "revision": 1, "next_update_date": "2027-01-29"}
        self.assertEqual(self.workflow(staff, copy)[0], 409)
        self.assertEqual(self.workflow(staff, approve)[0], 403)
        self.assertEqual(self.workflow(reviewer, edit)[0], 403)
        self.assertEqual(self.workflow(reviewer, approve), (200, {"revision": 1}))
        self.assertTrue(current_update(staff)["approved"])
        self.assertEqual(self.workflow(staff, copy), (200, {"text": expected}))
        self.assertEqual(self.workflow(reviewer, copy)[0], 403)

        self.assertEqual(self.workflow(outsider)[0], 404)
        self.assertEqual(self.workflow(outsider, school=BAOBAB, period=f"{ACACIA}-pilot")[0], 404)
        self.assertEqual(self.workflow(outsider, school=BAOBAB)[1]["reports"], [])
        for operation in (draft, copy, edit):
            self.assertEqual(self.workflow(outsider, operation)[0], 404)
            self.assertEqual(self.workflow(outsider, operation, school=BAOBAB)[0], 404)
        self.assertEqual(self.workflow(foreign_reviewer, approve)[0], 404)
        self.assertEqual(self.workflow(foreign_reviewer, approve, school=BAOBAB)[0], 404)
        second_report = self.workflow(staff, {"operation": "draft", "finding_id": "Q01"})[1]["id"]
        self.assertEqual(self.workflow(staff, {**copy, "report_id": second_report})[0], 404)

        self.assertEqual(self.workflow(staff, edit), (200, {"revision": 2}))
        self.assertFalse(current_update(reviewer)["approved"])
        self.assertEqual(self.workflow(staff, copy)[0], 409)
        self.assertEqual(self.workflow(staff, {**copy, "revision": 2})[0], 409)
        self.assertEqual(self.workflow(staff, edit)[0], 409)
        self.assertEqual(self.workflow(reviewer, approve)[0], 409)
        self.assertEqual(self.workflow(reviewer, {**approve, "revision": 2})[0], 200)
        self.assertEqual(self.workflow(staff, {**copy, "revision": 2}),
                         (200, {"text": expected.replace("22 January", "29 January")}))
        with closing(survey.connect(self.path)) as db:
            saved = db.execute("SELECT revision, approved_by FROM student_update_revisions WHERE action_id = ? ORDER BY revision",
                               (action["id"],))
            self.assertEqual([tuple(row) for row in saved], [(1, "acacia-reviewer"), (2, "acacia-reviewer")])
            # An older approved revision might predate disclosure checks.
            db.execute("""INSERT INTO student_update_revisions VALUES
                           (?, 3, 'Only 3 students raised the issue.', 'The school reviewed the issue.',
                            '2027-01-29', 'acacia-admin', 1, 'acacia-reviewer', 2)""", (action["id"],))
        self.assertFalse(current_update(staff)["shareable"])
        self.assertEqual(self.workflow(staff, {**copy, "revision": 3})[1]["code"], "unsafe_update_wording")
        self.server.privacy_minimum = 11
        self.assertEqual(self.workflow(staff)[1]["reports"], [])
        self.assertEqual(self.workflow(staff, {**copy, "revision": 2})[0], 404)

    def test_workflow_owner_and_verifier_must_be_different_even_after_role_change(self):
        staff = self.sign_in()
        owner = self.workflow_account("action-owner", role="staff")
        reviewer = self.workflow_account("reviewer")
        report_id = self.workflow(staff, {"operation": "draft", "finding_id": "Q01"})[1]["id"]
        self.assertEqual(self.workflow(reviewer, {"operation": "approve", "report_id": report_id})[0], 200)
        action_id = self.workflow(staff, {
            "operation": "create_action", "report_id": report_id, "finding_id": "Q01",
            "owner": "action-owner", "due_date": "2027-01-15", "agreed_action": "Trial a classroom check-in.",
        })[1]["id"]
        update = {"operation": "change_action", "report_id": report_id, "action_id": action_id, "note": "Synthetic note"}
        self.assertEqual(self.workflow(staff, {**update, "state": "in_progress"})[0], 403)
        self.assertEqual(self.workflow(owner, {**update, "state": "in_progress"})[0], 200)
        self.assertEqual(self.workflow(owner, {**update, "state": "completed"})[0], 200)
        verify = {**update, "state": "verified"}
        outsider = self.workflow_account("baobab-reviewer", BAOBAB)
        self.assertEqual(self.workflow(outsider, verify)[0], 404)
        self.assertEqual(self.workflow(outsider, verify, school=BAOBAB)[0], 404)
        promoted = self.workflow_account("action-owner")
        self.assertEqual(self.workflow(owner, verify)[0], 401)
        self.assertEqual(self.workflow(promoted, verify)[0], 403)
        self.assertEqual(self.workflow(reviewer, verify)[0], 200)

    def test_login_is_required_and_protected(self):
        invitation = survey.issue_invitation(self.path)
        self.assertEqual(self.request("GET", "/admin")[0], 200)
        self.assertEqual(self.report(None)[0], 401)
        self.assertEqual(self.request("GET", "/api/admin/schools",
                                      headers={"Authorization": f"Bearer {invitation}"})[0], 401)
        credentials = {"username": "acacia-admin", "password": PASSWORD}
        for origin in (None, "https://example.com"):
            self.assertEqual(self.request("POST", "/api/admin/login", payload=credentials, origin=origin)[0], 403)
        wrong = self.login(password="incorrect password")
        unknown = self.login(username="unknown-admin")
        self.assertEqual(wrong[:2], unknown[:2])
        self.assertEqual(wrong[0], 401)
        self.assertIsNone(wrong[2]["Set-Cookie"])
        status, _, headers = self.login()
        self.assertEqual(status, 200)
        for attribute in ("HttpOnly", "SameSite=Strict", "Secure", "Path=/api/admin"):
            self.assertIn(attribute, headers["Set-Cookie"])
        self.assertNotIn("Domain=", headers["Set-Cookie"])
        self.assertEqual(headers["Cache-Control"], "no-store")
        name, _, raw_token = headers["Set-Cookie"].split(";", 1)[0].partition("=")
        self.assertEqual(name, f"{admin.COOKIE_NAME}_{self.server.server_port}")
        with closing(survey.connect(self.path)) as db:
            credential = admin.browser_credential(raw_token, self.server.server_port)
            self.assertEqual(db.execute("SELECT token_hash FROM administrator_sessions").fetchone()[0],
                             survey.digest(credential))
            salt, verifier = db.execute("SELECT password_salt, password_hash FROM administrators").fetchone()
            self.assertEqual(len(salt), 16)
            self.assertEqual(verifier, admin.password_hash(PASSWORD, salt))

    def test_admin_origin_and_port_bound_sessions(self):
        cookie = self.sign_in()
        endpoint = "/api/admin/schools"
        status, _, headers = self.request("GET", endpoint, cookie=cookie,
                                          headers={"Sec-Fetch-Site": "same-origin"})
        self.assertEqual(status, 200)
        self.assertIsNone(headers["Access-Control-Allow-Origin"])
        self.assertEqual(headers["Cross-Origin-Resource-Policy"], "same-origin")
        self.assertIn("form-action 'self'", headers["Content-Security-Policy"])
        self.assertIn("frame-ancestors 'none'", headers["Content-Security-Policy"])
        self.assertNotIn("Python", headers["Server"])
        for origin, site in (("http://127.0.0.1:65535", None), (None, "same-site"), (None, "cross-site")):
            metadata = {"Sec-Fetch-Site": site} if site else {}
            self.assertEqual(self.request("GET", endpoint, cookie=cookie, origin=origin, headers=metadata)[0], 403)
        self.assertEqual(self.request("POST", "/api/admin/logout", cookie=cookie, origin=self.origin,
                                      headers={"Sec-Fetch-Site": "same-site"})[0], 403)
        self.assertEqual(self.request("GET", endpoint, cookie=f"{cookie}; {cookie}")[0], 401)
        with SurveyServer(self.path, 0) as other:
            worker = Thread(target=other.serve_forever, kwargs={"poll_interval": 0.02}, daemon=True)
            worker.start()
            try:
                relabeled = f"{admin.COOKIE_NAME}_{other.server_port}={cookie.partition('=')[2]}"
                with closing(HTTPConnection(HOST, other.server_port, timeout=10)) as client:
                    client.request("GET", endpoint, headers={"Cookie": relabeled})
                    self.assertEqual(client.getresponse().status, 401)
            finally:
                other.shutdown()
                worker.join()
        self.assertEqual(self.request("GET", endpoint, cookie=cookie)[0], 200)
        self.assertEqual(self.request("GET", endpoint, cookie=cookie,
                                      headers={"Host": "unexpected.invalid"})[0], 400)
        for path in ("/.env", "/app.py", "/demo-data/feedback.sqlite3", "/api/admin/export"):
            self.assertEqual(self.request("GET", path, cookie=cookie)[0], 404)

    def test_admin_errors_do_not_expose_internals_or_create_a_database(self):
        cookie = self.sign_in()
        with patch("admin.report", side_effect=RuntimeError("synthetic private diagnostic")):
            self.assertEqual(self.report(cookie), (500, {
                "code": "internal_error", "message": "The server could not complete this request.",
            }))
        missing_db = self.path.with_name("missing database.sqlite3")
        with patch.object(self.server, "db_path", missing_db):
            status, data = self.report(cookie)
            self.assertEqual((status, data["code"]), (503, "storage_unavailable"))
            self.assertNotIn(missing_db.name, data["message"])
        self.assertFalse(missing_db.exists())
        self.assertEqual(self.report(cookie)[0], 200)

    def test_school_grants_apply_to_school_list_and_every_report(self):
        cookie = self.sign_in()
        status, data, _ = self.request("GET", "/api/admin/schools", cookie=cookie)
        self.assertEqual(status, 200)
        self.assertEqual([school["id"] for school in data["schools"]], [ACACIA])
        self.assertEqual(self.report(cookie)[0], 200)
        denied = self.report(cookie, BAOBAB)
        self.assertEqual(denied[0], 404)
        self.assertEqual(denied, self.report(cookie, "missing-school"))
        self.assertEqual(denied, self.report(cookie, "Quoted 'school'"))
        self.assertEqual(denied, self.report(cookie, ACACIA, f"{BAOBAB}-pilot"))
        admin.configure_account(self.path, "both-schools", PASSWORD, [ACACIA, BAOBAB])
        both = self.sign_in("both-schools")
        self.assertEqual(self.report(both, BAOBAB)[0], 200)
        self.assertEqual(self.report(both, ACACIA, f"{BAOBAB}-pilot"), denied)
        self.assertEqual(self.request("GET", "/api/admin/report?school=a&school=b&period=c", cookie=both)[0], 400)

    def test_sessions_rotate_expire_and_are_revoked_on_logout_or_grant_change(self):
        old = self.sign_in()
        current = self.sign_in(cookie=old)
        self.assertNotEqual(old, current)
        self.assertEqual(self.report(old)[0], 401)
        self.assertEqual(self.request("POST", "/api/admin/logout", cookie=current, origin="https://example.com")[0], 403)
        self.assertEqual(self.report(current)[0], 200)
        status, _, headers = self.request("POST", "/api/admin/logout", cookie=current, origin=self.origin)
        self.assertEqual(status, 200)
        self.assertIn("Max-Age=0", headers["Set-Cookie"])
        self.assertEqual(self.report(current)[0], 401)
        expired = self.sign_in()
        with closing(survey.connect(self.path)) as db:
            db.execute("UPDATE administrator_sessions SET expires_at = 0")
        self.assertEqual(self.report(expired)[0], 401)
        self.assertEqual(self.workflow(expired)[0], 401)
        self.assertEqual(self.workflow(expired, {"operation": "draft", "finding_id": "Q01"})[0], 401)
        changed = self.sign_in()
        admin.configure_account(self.path, "acacia-admin", PASSWORD, [BAOBAB])
        self.assertEqual(self.report(changed)[0], 401)
        current = self.sign_in()
        self.assertEqual(self.report(current)[0], 404)
        self.assertEqual(self.report(current, BAOBAB)[0], 200)

    def test_login_attempt_limit_covers_different_usernames(self):
        with patch.object(admin, "LOGIN_LIMIT", 2):
            self.assertEqual(self.login(username="unknown")[0], 401)
            self.assertEqual(self.login(password="incorrect password")[0], 401)
            self.assertEqual(self.login()[0], 429)

    def test_counts_means_and_question_suppression(self):
        # The seed command can be rerun without adding a second batch of answers.
        dashboard_demo.seed(self.path)
        status, data = self.report(self.sign_in())
        self.assertEqual(status, 200)
        self.assertEqual(data["version"], 3)
        self.assertEqual((data["minimum"], data["total_submissions"], data["valid_responses"]), (10, 30, 20))
        questions = {question["id"]: question for question in data["questions"]}
        self.assertEqual(list(questions), [f"Q{number:02}" for number in range(1, 17)])
        self.assertEqual((questions["Q01"]["valid_ratings"], questions["Q01"]["mean"]), (20, 4.0))
        self.assertEqual(questions["Q01"]["completeness"], 66.7)
        self.assertEqual(questions["Q01"]["distribution"], [
            {"label": "Unfavourable", "count": 0, "percent": 0.0},
            {"label": "Neutral", "count": 10, "percent": 50.0},
            {"label": "Favourable", "count": 10, "percent": 50.0},
        ])
        self.assertEqual((questions["Q02"]["valid_ratings"], questions["Q02"]["mean"]), (None, None))
        self.assertIsNone(questions["Q02"]["distribution"])
        self.assertEqual((questions["Q03"]["valid_ratings"], questions["Q03"]["mean"]), (20, None))
        self.assertIsNone(questions["Q03"]["distribution"])
        self.assertIsNone(questions["Q04"]["mean"])
        self.assertEqual(questions["Q04"]["distribution"][2]["percent"], 100.0)
        self.assertEqual(data["priorities"], {"respondents": 20, "options": [
            {"label": "Learning materials", "count": 20, "percent": 100.0},
            {"label": "Meals", "count": 10, "percent": 50.0},
        ]})

    def test_whole_period_suppression_and_configurable_threshold(self):
        admin.configure_account(self.path, "baobab-admin", PASSWORD, [BAOBAB])
        cookie = self.sign_in("baobab-admin")
        self.assertEqual(self.report(cookie, BAOBAB), (200, {
            "version": 3, "minimum": 10, "closed": True, "total_submissions": None, "valid_responses": None,
            "questions": [], "priorities": None,
        }))
        self.server.privacy_minimum = 6
        status, data = self.report(cookie, BAOBAB)
        self.assertEqual(status, 200)
        self.assertEqual((data["total_submissions"], data["valid_responses"]), (6, 6))
        self.assertEqual((data["questions"][0]["valid_ratings"], data["questions"][0]["mean"]), (6, None))
        self.assertIsNone(data["questions"][0]["distribution"])

    def test_complementary_suppression_and_priority_only_answers(self):
        admin.configure_account(self.path, "juniper-admin", PASSWORD, [survey.SCHOOL_ID])
        cookie = self.sign_in("juniper-admin")
        for index in range(21):
            answers = {"Q01": 4} if index < 10 else {"Q17": ["meals"]} if index < 20 else {"Q01": "not_sure"}
            if index < 9:
                answers["Q02"] = 3
            payload = {"version": VERSION, "assent_version": ASSENT_VERSION, "assent": True, "answers": answers}
            survey.submit(self.path, survey.issue_invitation(self.path), str(uuid.uuid4()), payload)
        before = self.report(cookie, survey.SCHOOL_ID, survey.WINDOW_ID)[1]
        self.assertEqual(before, {
            "version": 3, "minimum": 10, "closed": False, "total_submissions": None,
            "valid_responses": None, "questions": [], "priorities": None,
        })
        survey.submit(self.path, survey.issue_invitation(self.path), str(uuid.uuid4()), {**payload, "answers": {}})
        self.assertEqual(self.report(cookie, survey.SCHOOL_ID, survey.WINDOW_ID), (200, before))
        with closing(survey.connect(self.path)) as db:
            db.execute("UPDATE survey_windows SET status = 'closed' WHERE id = ?", (survey.WINDOW_ID,))
        status, data = self.report(cookie, survey.SCHOOL_ID, survey.WINDOW_ID)
        self.assertEqual(status, 200)
        self.assertEqual((data["total_submissions"], data["valid_responses"]), (22, None))
        self.assertEqual((data["questions"][0]["valid_ratings"], data["questions"][0]["mean"]), (10, 4.0))
        self.assertEqual((data["questions"][1]["valid_ratings"], data["questions"][1]["mean"]), (None, None))

    def test_priority_denominator_includes_exclusive_choices_and_excludes_skips(self):
        admin.configure_account(self.path, "juniper-admin", PASSWORD, [survey.SCHOOL_ID])
        cookie = self.sign_in("juniper-admin")
        for index in range(40):
            choices = ["learning_materials", "meals"] if index < 10 else ["learning_materials"]
            if 20 <= index < 30:
                choices = ["none"] if index % 2 else ["not_sure"]
            if index >= 30:
                choices = []
            payload = {
                "version": VERSION, "assent_version": ASSENT_VERSION, "assent": True,
                "answers": {"Q17": choices},
            }
            survey.submit(self.path, survey.issue_invitation(self.path), str(uuid.uuid4()), payload)
        with closing(survey.connect(self.path)) as db:
            db.execute("UPDATE survey_windows SET status = 'closed' WHERE id = ?", (survey.WINDOW_ID,))
        _, data = self.report(cookie, survey.SCHOOL_ID, survey.WINDOW_ID)
        self.assertEqual(data["valid_responses"], 30)
        self.assertEqual(data["priorities"], {"respondents": 30, "options": [
            {"label": "Learning materials", "count": 20, "percent": 66.7},
            {"label": "Meals", "count": 10, "percent": 33.3},
        ]})
        self.assertTrue(all(item["valid_ratings"] is None for item in data["questions"]))

    def test_rating_bins_and_priority_complements_at_threshold(self):
        from collections import Counter

        for n in (9, 10, 11):
            with self.subTest(size=n):
                metrics = admin.rating_metrics(Counter({1: 20, 5: n}), 30 + n, 20 + n, 10)
                self.assertEqual(metrics["valid_ratings"], 20 + n)
                self.assertEqual(metrics["distribution"] is None, n < 10)
                self.assertEqual(metrics["mean"] is None, n < 10)
                question = {"exclusive": ["none"], "options": [("meals", "Meals"), ("none", "None")]}
                priorities = admin.priority_metrics(question, {'["meals"]': 20, '["none"]': n}, 20 + n, 20 + n, 10)
                self.assertEqual(len(priorities["options"]), int(n >= 10))

    def test_rehearsal_seeds_exactly_two_thousand_and_keeps_scopes_separate(self):
        path = self.path.with_name("rehearsal.sqlite3")
        survey.initialize(path)
        dashboard_demo.seed(path, rehearsal=True)
        dashboard_demo.seed(path, rehearsal=True)
        counts = survey.counts(path)
        self.assertEqual((counts["submissions"], counts["consumed_invitations"]), (2000, 2000))
        admin.configure_account(path, "acacia-admin", PASSWORD, [ACACIA])
        session = admin.login(path, {"username": "acacia-admin", "password": PASSWORD}, "")
        data = admin.report(path, session, ACACIA, f"{ACACIA}-pilot", 10)
        self.assertEqual((data["total_submissions"], data["valid_responses"]), (1994, 1334))
        with self.assertRaises(survey.SurveyError) as forbidden:
            admin.report(path, session, BAOBAB, f"{BAOBAB}-pilot", 10)
        self.assertEqual(forbidden.exception.status, 404)
        with self.assertRaises(ValueError):
            dashboard_demo.seed(self.path, rehearsal=True)
        self.assertEqual(survey.counts(self.path)["submissions"], 36)


if __name__ == "__main__":
    unittest.main()
