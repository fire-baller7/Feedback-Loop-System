import json
import secrets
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
        self.assertEqual(data["version"], 2)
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
            "version": 2, "minimum": 10, "total_submissions": None, "valid_responses": None,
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
