import json
import secrets
import sqlite3
import time
import unittest
import uuid
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from http.client import HTTPConnection
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Barrier, Thread

from app import HOST, SurveyServer
from questionnaire import ASSENT_VERSION, VERSION
import survey


class SubmissionWorkflowTests(unittest.TestCase):
    def setUp(self):
        directory = self.enterContext(TemporaryDirectory())
        self.path = Path(directory) / "tests.sqlite3"
        survey.initialize(self.path)
        self.token = survey.issue_invitation(self.path)
        self.key = str(uuid.uuid4())
        self.server = self.enterContext(SurveyServer(self.path, 0))
        worker = Thread(target=self.server.serve_forever, kwargs={"poll_interval": 0.02}, daemon=True)
        worker.start()
        self.addCleanup(worker.join)
        self.addCleanup(self.server.shutdown)
        self.payload = {
            "version": VERSION,
            "assent_version": ASSENT_VERSION,
            "assent": True,
            "answers": {"Q01": 4, "Q02": "not_sure", "Q17": ["learning_materials", "drinking_water"]},
        }

    def request(self, method, route, body=None, headers=None):
        with closing(HTTPConnection(HOST, self.server.server_port, timeout=10)) as client:
            client.request(method, route, body=body, headers=headers or {})
            response = client.getresponse()
            data = response.read()
            if response.headers.get_content_type() == "application/json":
                data = json.loads(data)
            return response.status, data

    def post(self, payload, *, key=None, token=None):
        return self.request("POST", "/api/responses", body=json.dumps(payload).encode("utf-8"), headers={
            "Authorization": f"Bearer {self.token if token is None else token}",
            "Idempotency-Key": self.key if key is None else key,
            "Content-Type": "application/json",
        })

    def assert_counts(self, submissions, answers, consumed):
        counts = survey.counts(self.path)
        self.assertEqual((counts["submissions"], counts["answers"], counts["consumed_invitations"]),
                         (submissions, answers, consumed))

    def test_database_preflight_detects_outdated_schema_and_foreign_key_violations(self):
        survey.verify_database(self.path, integrity=True)
        with closing(survey.connect(self.path)) as db:
            db.execute("DROP INDEX submissions_by_window")
        with self.assertRaisesRegex(ValueError, "schema is incomplete"):
            survey.verify_database(self.path)
        survey.initialize(self.path)
        survey.verify_database(self.path, integrity=True)
        self.assert_counts(0, 0, 0)
        with closing(sqlite3.connect(self.path)) as db, db:
            db.execute("INSERT INTO invitations VALUES ('synthetic-orphan', 'unknown-window', 1)")
        with self.assertRaisesRegex(ValueError, "foreign-key violations"):
            survey.verify_database(self.path, integrity=True)

    def test_invitation_loads_the_frozen_structured_questionnaire(self):
        survey.initialize(self.path)
        self.assertEqual(survey.counts(self.path), {
            "schools": 1, "periods": 1, "questionnaire_versions": 1, "invitations": 1,
            "submissions": 0, "answers": 0, "consumed_invitations": 0,
        })
        self.assertEqual(self.request("GET", "/")[0], 200)
        status, form = self.request("GET", "/api/survey", headers={"Authorization": f"Bearer {self.token}"})
        self.assertEqual(status, 200)
        self.assertEqual(form["school"], "Juniper Ridge Demonstration School")
        self.assertEqual(form["version"], VERSION)
        self.assertEqual([question["id"] for question in form["questions"]], [f"Q{i:02}" for i in range(1, 18)])
        self.assertEqual(form["disabled_questions"], ["Q18", "Q19"])
        with closing(survey.connect(self.path)) as db:
            self.assertEqual(db.execute("SELECT token_hash FROM invitations").fetchone()[0], survey.digest(self.token))
            with self.assertRaisesRegex(sqlite3.IntegrityError, "Survey version is assigned to a window"):
                db.execute("UPDATE survey_versions SET registry_json = '{}' WHERE id = ?", (VERSION,))
        self.assert_counts(0, 0, 0)

    def test_invalid_submissions_leave_token_available_for_one_valid_save_and_replay(self):
        invalid_payloads = [
            {**self.payload, "assent": False},
            {**self.payload, "assent": 1},
            {**self.payload, "assent_version": "stale"},
            {**self.payload, "version": "stale"},
            {**self.payload, "school_id": "another-school"},
        ] + [
            {**self.payload, "answers": answers}
            for answers in (
                {"Q01": 6}, {"Q01": True}, {"Q01": 4.0}, {"Q01": "4"},
                {"Q17": ["none", "meals"]}, {"Q17": ["not_sure", "meals"]},
                {"Q17": ["meals", "meals"]}, {"Q17": ["workload", "meals", "other", "drinking_water"]},
                {"Q18": "Synthetic comment"}, {"Q19": "Synthetic comment"}, {"Q99": 2},
            )
        ]
        for payload in invalid_payloads:
            with self.subTest(payload=payload):
                status, response = self.post(payload)
                self.assertEqual(status, 422)
                self.assertEqual(response["code"], "invalid_submission")
                self.assert_counts(0, 0, 0)

        status, created = self.post(self.payload)
        self.assertEqual(status, 201)
        self.assertFalse(created["replayed"])
        receipt = created["receipt"]
        self.assert_counts(1, 17, 1)
        with closing(survey.connect(self.path)) as db:
            row = db.execute("SELECT window_id, version_id, assent_version, status FROM submissions WHERE id = ?",
                             (receipt,)).fetchone()
            self.assertEqual(tuple(row), (survey.WINDOW_ID, VERSION, ASSENT_VERSION, "accepted"))
            values = {row[0]: (row[1], row[2]) for row in db.execute(
                "SELECT question_id, value_json, missing_reason FROM answers WHERE submission_id = ?", (receipt,))}
            self.assertEqual(values["Q01"], ("4", None))
            self.assertEqual(values["Q02"], (None, "not_sure"))
            self.assertEqual(values["Q03"], (None, "skipped"))
            self.assertEqual(json.loads(values["Q17"][0]), ["learning_materials", "drinking_water"])
            self.assertNotIn("Q18", values)
            self.assertNotIn("Q19", values)

        self.assertEqual(self.post(self.payload), (200, {"receipt": receipt, "replayed": True}))
        changed = {**self.payload, "answers": {"Q01": 5}}
        self.assertEqual(self.post(changed)[1]["code"], "idempotency_conflict")
        self.assertEqual(self.post(self.payload, key=str(uuid.uuid4()))[1]["code"], "invitation_used")
        self.assert_counts(1, 17, 1)

    def test_wrong_expired_and_closed_invitations_and_late_replay(self):
        self.assertEqual(self.post(self.payload, token=secrets.token_urlsafe(32))[0], 404)
        expired = survey.issue_invitation(self.path)
        spare = survey.issue_invitation(self.path)
        with closing(survey.connect(self.path)) as db:
            db.execute("UPDATE invitations SET expires_at = ? WHERE token_hash = ?", (int(time.time()) - 1, survey.digest(expired)))
        self.assertEqual(self.post(self.payload, token=expired)[0], 404)
        self.assert_counts(0, 0, 0)

        status, first = self.post(self.payload)
        self.assertEqual(status, 201)
        with closing(survey.connect(self.path)) as db:
            db.execute("UPDATE invitations SET expires_at = ? WHERE token_hash = ?", (int(time.time()) - 1, survey.digest(self.token)))
            db.execute("UPDATE survey_windows SET status = 'closed'")
        self.assertEqual(self.post(self.payload, token=spare)[0], 410)
        self.assertEqual(self.post(self.payload), (200, {"receipt": first["receipt"], "replayed": True}))
        self.assert_counts(1, 17, 1)

    def test_one_token_allows_only_one_concurrent_commit(self):
        barrier = Barrier(2, timeout=5)

        def send(key):
            barrier.wait()
            return self.post(self.payload, key=key)[0]

        with ThreadPoolExecutor(max_workers=2) as executor:
            self.assertEqual(sorted(executor.map(send, [self.key, str(uuid.uuid4())])), [201, 409])
        self.assert_counts(1, 17, 1)

    def test_storage_failure_rolls_back_answers_and_token_consumption(self):
        with closing(survey.connect(self.path)) as db:
            db.execute("""CREATE TRIGGER fail_redemption AFTER INSERT ON redemptions
                          BEGIN SELECT RAISE(ABORT, 'simulated write failure'); END""")
            self.assertEqual(self.post(self.payload)[0], 503)
            self.assert_counts(0, 0, 0)
            db.execute("DROP TRIGGER fail_redemption")
        self.assertEqual(self.post(self.payload)[0], 201)
        self.assert_counts(1, 17, 1)

    def test_duplicate_json_keys_and_oversized_bodies_are_rejected(self):
        headers = {"Authorization": f"Bearer {self.token}", "Idempotency-Key": self.key,
                   "Content-Type": "application/json"}
        duplicate = b'{"answers":{"Q01":4,"Q01":5}}'
        self.assertEqual(self.request("POST", "/api/responses", duplicate, headers)[0], 400)
        self.assertEqual(self.request("POST", "/api/responses", b'{"answers":{"Q01":NaN}}', headers)[0], 400)
        self.assertEqual(self.request("POST", "/api/responses", b" " * 8193, headers)[0], 413)
        self.assert_counts(0, 0, 0)

    def test_optional_answers_can_all_be_skipped(self):
        self.assertEqual(self.post({**self.payload, "answers": {"Q17": []}})[0], 201)
        with closing(survey.connect(self.path)) as db:
            reasons = {row[0] for row in db.execute("SELECT DISTINCT missing_reason FROM answers")}
            self.assertEqual(reasons, {"skipped"})
        self.assert_counts(1, 17, 1)

    def test_response_has_only_receipt_and_no_identifying_columns(self):
        self.assertEqual(self.post({**self.payload, "student_name": "Synthetic name"})[0], 422)
        status, result = self.post(self.payload)
        self.assertEqual(status, 201)
        self.assertEqual(set(result), {"receipt", "replayed"})
        with closing(survey.connect(self.path)) as db:
            for table, expected in (
                ("invitations", {"token_hash", "window_id", "expires_at"}),
                ("submissions", {"id", "window_id", "version_id", "assent_version", "submitted_at", "status"}),
                ("answers", {"submission_id", "question_id", "value_json", "missing_reason"}),
                ("redemptions", {"token_hash", "idempotency_key", "payload_hash", "submission_id"}),
            ):
                self.assertEqual({row["name"] for row in db.execute(f"PRAGMA table_info({table})")}, expected)
            self.assertEqual(db.execute("SELECT token_hash FROM redemptions").fetchone()[0], survey.digest(self.token))
        self.assertEqual(self.post(self.payload, key=str(uuid.uuid4()))[0], 409)
        self.assert_counts(1, 17, 1)


if __name__ == "__main__":
    unittest.main()
