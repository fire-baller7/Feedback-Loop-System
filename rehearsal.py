import hmac
import re
import time
import uuid
from contextlib import closing
from datetime import datetime, timedelta, timezone

import admin
import claude_draft
import dashboard_demo
import survey
import workflow
from questionnaire import REGISTRY, VERSION


STAFF = "demo-staff"
REVIEWER = "demo-reviewer"
ACACIA = "acacia-demo"
BAOBAB = "baobab-demo"
PERIOD = f"{ACACIA}-pilot"
REPORT_ID = str(uuid.uuid5(uuid.NAMESPACE_URL, "urn:funded-futures:stakeholder-demo:v1"))
INTERACTIVE_PERIOD = re.compile(r"synthetic-pilot(?:-[0-9a-f]{32})?")
UNSAFE_DB = "Use a separate database created by the stakeholder demo command."


def require_demo_database(db):
    marker = db.execute("SELECT 1 FROM sqlite_schema WHERE type = 'table' AND name = 'stakeholder_demo'").fetchone()
    if not marker or not db.execute("SELECT 1 FROM stakeholder_demo WHERE id = 1").fetchone():
        raise ValueError(UNSAFE_DB)
    version = [tuple(row) for row in db.execute("SELECT id, approval_reference, registry_json FROM survey_versions")]
    if version != [(VERSION, "synthetic-demo-only", survey.canonical_json(REGISTRY))]:
        raise ValueError("The stakeholder database must use the fixed synthetic questionnaire.")
    schools = {row["id"] for row in db.execute("SELECT id FROM schools")}
    if not schools <= {survey.SCHOOL_ID, ACACIA, BAOBAB} or survey.SCHOOL_ID not in schools:
        raise ValueError("The stakeholder database contains a non-demo school.")
    for row in db.execute("SELECT id, school_id, version_id, status FROM survey_windows"):
        if row["school_id"] == survey.SCHOOL_ID:
            allowed = INTERACTIVE_PERIOD.fullmatch(row["id"])
        else:
            allowed = row["id"] == f"{row['school_id']}-pilot" and row["status"] == "closed"
        if not allowed or row["version_id"] != VERSION:
            raise ValueError("The stakeholder database contains a non-demo survey period.")
    if db.execute(
        """SELECT 1 FROM submissions s JOIN survey_windows w ON w.id = s.window_id
           LEFT JOIN synthetic_dashboard_submissions d ON d.submission_id = s.id
           WHERE w.school_id != ? AND d.submission_id IS NULL LIMIT 1""", (survey.SCHOOL_ID,),
    ).fetchone():
        raise ValueError("The closed demo periods must contain seeded synthetic submissions only.")


def ensure_account(path, username, password, schools, role):
    with closing(survey.connect(path)) as db:
        row = db.execute("SELECT password_salt, password_hash FROM administrators WHERE username = ?", (username,)).fetchone()
        grants = {tuple(grant) for grant in db.execute(
            """SELECT g.school_id, r.username IS NOT NULL FROM administrator_schools g
               LEFT JOIN administrator_reviewers r USING (username, school_id)
               WHERE g.username = ?""", (username,),
        )}
    expected = {(school, role == "reviewer") for school in schools}
    if row is None or grants != expected or not hmac.compare_digest(admin.password_hash(password, row[0]), row[1]):
        admin.configure_account(path, username, password, schools, role=role)


def seed_story(path):
    with closing(survey.connect(path)) as db, db:
        db.execute("BEGIN IMMEDIATE")
        if db.execute("SELECT 1 FROM report_versions WHERE id = ?", (REPORT_ID,)).fetchone():
            return
        minimum = admin.DEFAULT_PRIVACY_MINIMUM
        window = admin.authorized_period(db, STAFF, ACACIA, PERIOD)
        finding = workflow.select_finding(db, window, minimum, "Q01")
        workflow.save_report(db, REPORT_ID, PERIOD, finding, minimum, STAFF)
        settings = claude_draft.Settings()
        package = claude_draft.evidence_package(REPORT_ID, VERSION, finding)
        text = claude_draft.generate(settings, package, set())
        now = int(time.time())
        workflow.record_generation(db, (REPORT_ID, PERIOD, STAFF, now, settings.mode, settings.model,
                                        claude_draft.CONTRACT, survey.digest(claude_draft.SYSTEM)),
                                   "accepted", package, text)
        db.execute("UPDATE report_versions SET approved_by = ?, approved_at = ? WHERE id = ?", (REVIEWER, now, REPORT_ID))
        report = workflow.report_version(db, REPORT_ID, PERIOD, minimum)
        today = datetime.now(timezone(timedelta(hours=3))).date()
        action = workflow.create_action(db, report, {
            "finding_id": "Q01", "owner": STAFF, "due_date": (today + timedelta(days=7)).isoformat(),
            "agreed_action": "Trial a question check-in before the end of lessons.",
        }, STAFF, ACACIA)
        scope = {"report_id": REPORT_ID, "action_id": action["id"]}
        for state, actor, role, note in (
            ("in_progress", STAFF, "staff", "Trial started in the synthetic classroom."),
            ("completed", STAFF, "staff", "Synthetic trial checklist filed."),
            ("verified", REVIEWER, "reviewer", "Checked the synthetic trial checklist."),
        ):
            workflow.change_action(db, report, {**scope, "state": state, "note": note}, actor, role)
        workflow.student_update(db, report, {
            **scope, "operation": "draft_update",
            "what_students_raised": "Students asked for more time for questions in lessons.",
            "what_school_did": "Teachers added time for questions before lessons end.",
            "next_update_date": (today + timedelta(days=14)).isoformat(),
        }, STAFF, "staff", "draft_update")
        workflow.student_update(db, report, {**scope, "operation": "approve_update", "revision": 1},
                                REVIEWER, "reviewer", "approve_update")


def prepare(path, staff_password, reviewer_password):
    if staff_password == reviewer_password or any(
        not 15 <= len(value) <= 128 for value in (staff_password, reviewer_password)
    ):
        raise ValueError("Set two different demo account passwords, each 15–128 characters long.")
    if path.exists():
        with closing(survey.connect(path)) as db:
            require_demo_database(db)
        survey.initialize(path)
    else:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.touch(mode=0o600, exist_ok=False)
        survey.initialize(path, stakeholder_demo=True)
    dashboard_demo.seed(path)
    ensure_account(path, STAFF, staff_password, [ACACIA, BAOBAB, survey.SCHOOL_ID], "staff")
    ensure_account(path, REVIEWER, reviewer_password, [ACACIA], "reviewer")
    seed_story(path)
    survey.verify_database(path, integrity=True)


def invite(path):
    with closing(survey.connect(path)) as db, db:
        db.execute("BEGIN IMMEDIATE")
        require_demo_database(db)
        now = int(time.time())
        row = db.execute(
            """SELECT id FROM survey_windows WHERE school_id = ? AND status = 'open'
               AND opens_at <= ? AND closes_at > ? ORDER BY opens_at DESC LIMIT 1""",
            (survey.SCHOOL_ID, now, now),
        ).fetchone()
        if row:
            return survey.issue_in_window(db, row["id"], now)
        window = f"synthetic-pilot-{uuid.uuid4().hex}"
        db.execute(
            "INSERT INTO survey_windows VALUES (?, ?, ?, 'Synthetic invitation rehearsal', ?, ?, 'open')",
            (window, survey.SCHOOL_ID, VERSION, now, now + 7 * 86400),
        )
        return survey.issue_in_window(db, window, now)
