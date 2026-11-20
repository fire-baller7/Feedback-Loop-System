import json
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
import dashboard_demo
import survey
from app import HOST, SurveyServer
from questionnaire import ASSENT_VERSION, VERSION


ACACIA, BAOBAB = [school[0] for school in dashboard_demo.DEMO_SCHOOLS]
PASSWORD = "synthetic-green-pencil"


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
        self.assertEqual(headers["Cache-Control"], "no-store")
        raw_token = headers["Set-Cookie"].split(";", 1)[0].partition("=")[2]
        with closing(survey.connect(self.path)) as db:
            self.assertEqual(db.execute("SELECT token_hash FROM administrator_sessions").fetchone()[0],
                             survey.digest(raw_token))
            salt, verifier = db.execute("SELECT password_salt, password_hash FROM administrators").fetchone()
            self.assertEqual(len(salt), 16)
            self.assertEqual(verifier, admin.password_hash(PASSWORD, salt))

    def test_school_grants_apply_to_school_list_and_every_report(self):
        cookie = self.sign_in()
        status, data, _ = self.request("GET", "/api/admin/schools", cookie=cookie)
        self.assertEqual(status, 200)
        self.assertEqual([school["id"] for school in data["schools"]], [ACACIA])
        self.assertEqual(self.report(cookie)[0], 200)
        denied = self.report(cookie, BAOBAB)
        self.assertEqual(denied[0], 404)
        self.assertEqual(denied, self.report(cookie, "missing-school"))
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
        self.assertEqual((data["minimum"], data["total_submissions"], data["valid_responses"]), (10, 30, 20))
        questions = {question["id"]: question for question in data["questions"]}
        self.assertEqual(list(questions), [f"Q{number:02}" for number in range(1, 17)])
        self.assertEqual((questions["Q01"]["valid_ratings"], questions["Q01"]["mean"]), (20, 4.0))
        self.assertEqual((questions["Q02"]["valid_ratings"], questions["Q02"]["mean"]), (None, None))
        self.assertEqual((questions["Q03"]["valid_ratings"], questions["Q03"]["mean"]), (20, 3.95))

    def test_whole_period_suppression_and_configurable_threshold(self):
        admin.configure_account(self.path, "baobab-admin", PASSWORD, [BAOBAB])
        cookie = self.sign_in("baobab-admin")
        self.assertEqual(self.report(cookie, BAOBAB), (200, {
            "minimum": 10, "total_submissions": None, "valid_responses": None, "questions": [],
        }))
        self.server.privacy_minimum = 6
        status, data = self.report(cookie, BAOBAB)
        self.assertEqual(status, 200)
        self.assertEqual((data["total_submissions"], data["valid_responses"]), (6, 6))
        self.assertEqual((data["questions"][0]["valid_ratings"], data["questions"][0]["mean"]), (6, 4.0))

    def test_complementary_suppression_and_priority_only_answers(self):
        admin.configure_account(self.path, "juniper-admin", PASSWORD, [survey.SCHOOL_ID])
        cookie = self.sign_in("juniper-admin")
        for index in range(21):
            answers = {"Q01": 4} if index < 10 else {"Q17": ["meals"]} if index < 20 else {"Q01": "not_sure"}
            if index < 9:
                answers["Q02"] = 3
            payload = {"version": VERSION, "assent_version": ASSENT_VERSION, "assent": True, "answers": answers}
            survey.submit(self.path, survey.issue_invitation(self.path), str(uuid.uuid4()), payload)
        status, data = self.report(cookie, survey.SCHOOL_ID, survey.WINDOW_ID)
        self.assertEqual(status, 200)
        self.assertEqual((data["total_submissions"], data["valid_responses"]), (21, None))
        self.assertEqual((data["questions"][0]["valid_ratings"], data["questions"][0]["mean"]), (10, 4.0))
        self.assertEqual((data["questions"][1]["valid_ratings"], data["questions"][1]["mean"]), (None, None))

        # With nine more skipped submissions the remainder reaches the threshold.
        for _ in range(9):
            survey.submit(self.path, survey.issue_invitation(self.path), str(uuid.uuid4()), {**payload, "answers": {}})
        _, data = self.report(cookie, survey.SCHOOL_ID, survey.WINDOW_ID)
        self.assertEqual((data["total_submissions"], data["valid_responses"]), (30, 20))


if __name__ == "__main__":
    unittest.main()
