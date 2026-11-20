import json
import time
import uuid
from contextlib import closing
from datetime import date

import admin
import survey


def unavailable():
    return survey.SurveyError(404, "workflow_unavailable", "This report or action is unavailable.")


def conflict(message):
    return survey.SurveyError(409, "workflow_conflict", message)


def forbidden(message):
    return survey.SurveyError(403, "workflow_forbidden", message)


def staff_accounts(db, school):
    return [row["username"] for row in db.execute(
        """SELECT g.username FROM administrator_schools g
           LEFT JOIN administrator_reviewers r USING (username, school_id)
           WHERE g.school_id = ? AND r.username IS NULL ORDER BY g.username""",
        (school,),
    )]


def scope(db, token, school, period):
    username = admin.session_user(db, token)
    window = admin.authorized_period(db, username, school, period)
    reviewer = db.execute(
        "SELECT 1 FROM administrator_reviewers WHERE username = ? AND school_id = ?", (username, school),
    ).fetchone()
    return window, username, "reviewer" if reviewer else "staff"


def findings(db, window, minimum):
    # Reuse dashboard suppression. A rating with a withheld distribution cannot seed a draft.
    return [
        {key: item[key] for key in ("id", "prompt", "valid_ratings", "distribution")}
        for item in admin.report_data(db, window, minimum)["questions"]
        if item["distribution"] is not None
    ]


def action_history(db, action_id):
    return [dict(row) for row in db.execute(
        "SELECT state, actor, recorded_at, note FROM action_events WHERE action_id = ? ORDER BY id",
        (action_id,),
    )]


def period_closed(window):
    return window["status"] == "closed" or window["closes_at"] <= int(time.time())


def register(path, token, school, period, minimum):
    with closing(survey.connect(path)) as db, db:
        db.execute("BEGIN")
        window, username, role = scope(db, token, school, period)
        result = {"username": username, "role": role, "closed": period_closed(window),
                  "findings": [], "owners": [], "reports": []}
        if not result["closed"]:
            return result
        if role == "staff":
            result["findings"] = findings(db, window, minimum)
            if result["findings"]:
                result["owners"] = staff_accounts(db, school)
        for row in db.execute(
            """SELECT id, finding_json, drafted_by, drafted_at, approved_by, approved_at
               FROM report_versions WHERE window_id = ? AND privacy_minimum >= ?
               ORDER BY drafted_at DESC, rowid DESC""",
            (period, minimum),
        ):
            report = dict(row)
            report["finding"] = json.loads(report.pop("finding_json"))
            action = db.execute(
                "SELECT id, agreed_action, owner, due_date, created_by FROM actions WHERE report_id = ?",
                (row["id"],),
            ).fetchone()
            report["action"] = None
            if action:
                report["action"] = {**action, "history": action_history(db, action["id"])}
            result["reports"].append(report)
        return result


def text(payload, key, limit):
    value = payload.get(key)
    if not isinstance(value, str) or not 1 <= len(value.strip()) <= limit:
        raise survey.SurveyError(422, "invalid_workflow", f"{key.replace('_', ' ').capitalize()} is required (up to {limit} characters).")
    value = value.strip()
    if any((ord(char) < 32 and char not in "\n\r\t") or 0xD800 <= ord(char) <= 0xDFFF for char in value):
        raise survey.SurveyError(422, "invalid_workflow", "Use plain text in the action register.")
    return value


def report_version(db, report_id, period, minimum):
    row = db.execute(
        "SELECT * FROM report_versions WHERE id = ? AND window_id = ? AND privacy_minimum >= ?",
        (report_id, period, minimum),
    ).fetchone()
    if row is None:
        raise unavailable()
    return row


def add_event(db, action_id, state, actor, note=""):
    db.execute(
        "INSERT INTO action_events (action_id, state, actor, recorded_at, note) VALUES (?, ?, ?, ?, ?)",
        (action_id, state, actor, int(time.time()), note),
    )


def create_action(db, report, payload, username, school):
    if report["approved_by"] is None:
        raise conflict("Approve this report version before creating an action.")
    finding_id = text(payload, "finding_id", 64)
    if finding_id != report["finding_id"]:
        raise unavailable()
    owner = text(payload, "owner", 64)
    if owner not in staff_accounts(db, school):
        raise survey.SurveyError(422, "invalid_owner", "Choose a staff owner assigned to this school.")
    due_date = text(payload, "due_date", 10)
    try:
        if date.fromisoformat(due_date).isoformat() != due_date:
            raise ValueError()
    except ValueError:
        raise survey.SurveyError(422, "invalid_due_date", "Enter a real date in YYYY-MM-DD format.") from None
    action = text(payload, "agreed_action", 500)
    action_id = str(uuid.uuid4())
    inserted = db.execute(
        """INSERT INTO actions VALUES (?, ?, ?, ?, ?, ?, ?)
           ON CONFLICT (report_id, finding_id) DO NOTHING""",
        (action_id, report["id"], finding_id, action, owner, due_date, username),
    )
    if not inserted.rowcount:
        raise conflict("This finding already has an action.")
    add_event(db, action_id, "agreed", username)
    return {"id": action_id}


def change_action(db, report, payload, username, role):
    action_id = text(payload, "action_id", 36)
    action = db.execute(
        "SELECT owner, created_by FROM actions WHERE id = ? AND report_id = ?",
        (action_id, report["id"]),
    ).fetchone()
    if action is None:
        raise unavailable()
    state = text(payload, "state", 16)
    event = db.execute(
        "SELECT state, actor FROM action_events WHERE action_id = ? ORDER BY id DESC LIMIT 1",
        (action_id,),
    ).fetchone()
    if state == "verified":
        completed_by = event["actor"] if event["state"] == "completed" else None
        if role != "reviewer" or username in (action["owner"], action["created_by"], completed_by):
            raise forbidden("Another reviewer assigned to this school must verify the work.")
    elif role != "staff" or username != action["owner"]:
        raise forbidden("Only the assigned staff owner can record progress or completion.")
    allowed = {
        "agreed": ("in_progress",), "in_progress": ("in_progress", "completed"),
        "completed": ("verified",), "verified": (),
    }
    if state not in allowed[event["state"]]:
        raise conflict("This action cannot move to that state.")
    add_event(db, action_id, state, username, text(payload, "note", 500))
    return {"id": action_id}


def update(path, token, school, period, minimum, payload):
    with closing(survey.connect(path)) as db, db:
        db.execute("BEGIN IMMEDIATE")
        window, username, role = scope(db, token, school, period)
        if not period_closed(window):
            raise conflict("Close the survey period before using the action register.")
        if not isinstance(payload, dict):
            raise survey.SurveyError(422, "invalid_workflow", "Send an object with an operation.")
        operation = text(payload, "operation", 16)
        if operation == "draft":
            if role != "staff":
                raise forbidden("Only school staff can draft a report.")
            finding_id = text(payload, "finding_id", 64)
            finding = next((item for item in findings(db, window, minimum) if item["id"] == finding_id), None)
            if finding is None:
                raise unavailable()
            report_id = str(uuid.uuid4())
            db.execute(
                """INSERT INTO report_versions (id, window_id, finding_id, finding_json, privacy_minimum,
                                                drafted_by, drafted_at) VALUES (?, ?, ?, ?, ?, ?, ?)""",
                (report_id, period, finding_id, survey.canonical_json(finding), minimum, username, int(time.time())),
            )
            return {"id": report_id}
        report = report_version(db, text(payload, "report_id", 36), period, minimum)
        if operation == "approve":
            if role != "reviewer" or username == report["drafted_by"]:
                raise forbidden("Another reviewer assigned to this school must approve the report.")
            if report["approved_by"] is not None:
                raise conflict("This report version is already approved.")
            db.execute("UPDATE report_versions SET approved_by = ?, approved_at = ? WHERE id = ?",
                       (username, int(time.time()), report["id"]))
            return {"id": report["id"]}
        if operation == "create_action":
            if role != "staff":
                raise forbidden("Only school staff can create an action.")
            return create_action(db, report, payload, username, school)
        if operation == "change_action":
            return change_action(db, report, payload, username, role)
        raise survey.SurveyError(422, "invalid_workflow", "Choose a supported operation.")
