import hashlib
import json
import re
import secrets
import sqlite3
import time
import uuid
from contextlib import closing
from datetime import datetime, timezone
from pathlib import Path

from questionnaire import ASSENT_VERSION, NOTICE_VERSION, REGISTRY, VERSION


ROOT = Path(__file__).resolve().parent
DEFAULT_DB = ROOT / "demo-data" / "feedback.sqlite3"
SCHOOL_ID = "juniper-ridge-demo"
WINDOW_ID = "synthetic-pilot"
TOKEN_PATTERN = re.compile(r"[A-Za-z0-9_-]{43}")
IDEMPOTENCY_PATTERN = re.compile(r"[0-9a-f]{8}-[0-9a-f]{4}-4[0-9a-f]{3}-[89ab][0-9a-f]{3}-[0-9a-f]{12}")
SCHEMA = ROOT / "schema.sql"


class SurveyError(Exception):
    def __init__(self, status, code, message, field=None):
        super().__init__(message)
        self.status = status
        self.code = code
        self.field = field


def canonical_json(value):
    return json.dumps(value, sort_keys=True, separators=(",", ":"), allow_nan=False)


def digest(value):
    return hashlib.sha256(value.encode("utf-8")).hexdigest()


def connect(path, *, create=False):
    uri = Path(path).resolve().as_uri() + ("?mode=rwc" if create else "?mode=rw")
    db = sqlite3.connect(uri, uri=True, timeout=5, isolation_level=None)
    db.row_factory = sqlite3.Row
    db.execute("PRAGMA foreign_keys = ON")
    return db


def initialize(path, *, stakeholder_demo=False):
    path.parent.mkdir(parents=True, exist_ok=True)
    with closing(connect(path, create=True)) as db:
        db.executescript(SCHEMA.read_text(encoding="utf-8"))
        with db:
            db.execute("BEGIN IMMEDIATE")
            if stakeholder_demo:
                db.execute("INSERT INTO stakeholder_demo VALUES (1)")
            now = int(time.time())
            db.execute(
                "INSERT OR IGNORE INTO schools VALUES (?, ?, 1)",
                (SCHOOL_ID, "Juniper Ridge Demonstration School"),
            )
            db.execute(
                "INSERT OR IGNORE INTO survey_versions VALUES (?, 'en', ?, ?, ?, ?)",
                (VERSION, NOTICE_VERSION, ASSENT_VERSION, "synthetic-demo-only", canonical_json(REGISTRY)),
            )
            db.execute(
                "INSERT OR IGNORE INTO survey_windows VALUES (?, ?, ?, ?, ?, ?, 'open')",
                (WINDOW_ID, SCHOOL_ID, VERSION, "Synthetic pilot period", now, now + 7 * 86400),
            )


def schema_objects(db):
    return set(db.execute(
        "SELECT type, name FROM sqlite_schema WHERE type IN ('table', 'trigger', 'index') AND name NOT GLOB 'sqlite_*'"
    ))


def verify_database(path, *, integrity=False):
    uri = Path(path).resolve().as_uri() + "?mode=ro"
    with closing(sqlite3.connect(":memory:")) as expected, closing(sqlite3.connect(uri, uri=True)) as db:
        expected.executescript(SCHEMA.read_text(encoding="utf-8"))
        db.execute("BEGIN")
        objects = schema_objects(expected)
        if not objects <= schema_objects(db):
            raise ValueError("Database schema is incomplete. Run init with the same --db option.")
        for kind, name in sorted(objects):
            if kind == "table":
                query = "SELECT name FROM pragma_table_info(?)"
                if not set(expected.execute(query, (name,))) <= set(db.execute(query, (name,))):
                    raise ValueError("Database columns are incompatible. Check the schema before starting the server.")
        if integrity:
            if db.execute("PRAGMA integrity_check").fetchall() != [("ok",)]:
                raise ValueError("Database integrity check failed. Investigate a separate copy before serving.")
            if db.execute("PRAGMA foreign_key_check").fetchone() is not None:
                raise ValueError("Database has foreign-key violations. Investigate a separate copy before serving.")


def window_is_open(context, now):
    return (
        context["active"] == 1
        and context["status"] == "open"
        and context["opens_at"] <= now < context["closes_at"]
    )


def period_closed(window):
    return window["status"] == "closed" or window["closes_at"] <= int(time.time())


def issue_invitation(path):
    with closing(connect(path)) as db, db:
        db.execute("BEGIN IMMEDIATE")
        return issue_in_window(db, WINDOW_ID, int(time.time()))


def issue_in_window(db, window_id, now):
    context = db.execute(
        """SELECT w.*, s.active FROM survey_windows w
           JOIN schools s ON s.id = w.school_id WHERE w.id = ?""",
        (window_id,),
    ).fetchone()
    if context is None or not window_is_open(context, now):
        raise SurveyError(410, "window_closed", "The demo survey period is closed.")
    token = secrets.token_urlsafe(32)
    db.execute(
        "INSERT INTO invitations VALUES (?, ?, ?)",
        (digest(token), window_id, min(now + 7200, context["closes_at"])),
    )
    return token


def invitation_error():
    return SurveyError(404, "invitation_unavailable", "This invitation is invalid or has expired.")


def get_invitation(db, token):
    if not TOKEN_PATTERN.fullmatch(token):
        raise invitation_error()
    context = db.execute(
        """SELECT i.token_hash, i.expires_at, w.id AS window_id, w.label AS window_label,
                  w.opens_at, w.closes_at, w.status, s.active, s.label AS school_label,
                  v.id AS version_id, v.language, v.notice_version, v.assent_version, v.registry_json,
                  r.idempotency_key, r.payload_hash, r.submission_id
           FROM invitations i
           JOIN survey_windows w ON w.id = i.window_id
           JOIN schools s ON s.id = w.school_id
           JOIN survey_versions v ON v.id = w.version_id
           LEFT JOIN redemptions r ON r.token_hash = i.token_hash
           WHERE i.token_hash = ?""",
        (digest(token),),
    ).fetchone()
    if context is None:
        raise invitation_error()
    return context


def require_open(context, now):
    if not window_is_open(context, now):
        raise SurveyError(410, "window_closed", "This survey period is closed.")
    if now >= context["expires_at"]:
        raise invitation_error()


def public_survey(path, token):
    with closing(connect(path)) as db:
        context = get_invitation(db, token)
    require_open(context, int(time.time()))
    if context["submission_id"] is not None:
        raise SurveyError(409, "invitation_used", "This invitation has already been used.")
    return {
        "school": context["school_label"],
        "period": context["window_label"],
        "opens_at": datetime.fromtimestamp(context["opens_at"], timezone.utc).isoformat(),
        "closes_at": datetime.fromtimestamp(context["closes_at"], timezone.utc).isoformat(),
        "version": context["version_id"],
        "language": context["language"],
        "notice_version": context["notice_version"],
        "assent_version": context["assent_version"],
        **json.loads(context["registry_json"]),
    }


def invalid(field, message):
    return SurveyError(422, "invalid_submission", message, field)


def validate_submission(payload, context):
    if set(payload) != {"version", "assent_version", "assent", "answers"}:
        raise invalid("submission", "Send only version, assent_version, assent and answers.")
    if payload["version"] != context["version_id"]:
        raise invalid("version", "Use the questionnaire version assigned to this invitation.")
    if payload["assent"] is not True or payload["assent_version"] != context["assent_version"]:
        raise invalid("assent", "Choose to take part using the current participation statement.")
    answers = payload["answers"]
    if not isinstance(answers, dict):
        raise invalid("answers", "Send answers as an object with one value per question.")

    registry = json.loads(context["registry_json"])
    questions = {question["id"]: question for question in registry["questions"]}
    for question_id in answers.keys() - questions.keys():
        if question_id in registry["disabled_questions"]:
            raise invalid(question_id, "Free-text questions are disabled for this questionnaire.")
        raise invalid("answers", "Use only question IDs from the assigned questionnaire.")

    rows = []
    for question_id, question in questions.items():
        value = answers.get(question_id)
        if question_id not in answers:
            rows.append((question_id, None, "skipped"))
        elif question["kind"] == "rating":
            options = [code for code, _label in registry["rating_options"]]
            if type(value) not in (int, str) or value not in options:
                raise invalid(question_id, "Choose a rating from 1 to 5 or one listed reason.")
            if type(value) is int:
                rows.append((question_id, canonical_json(value), None))
            else:
                rows.append((question_id, None, value))
        else:
            rows.append((question_id, *validate_priorities(question, value)))
    return rows


def validate_priorities(question, value):
    allowed = {code for code, _label in question["options"]}
    if not isinstance(value, list) or len(value) > question["maximum"]:
        raise invalid(question["id"], "Choose up to three priorities.")
    if any(not isinstance(code, str) or code not in allowed for code in value):
        raise invalid(question["id"], "Choose only listed priorities.")
    choices = set(value)
    if len(choices) != len(value):
        raise invalid(question["id"], "Choose each priority once.")
    if len(choices) > 1 and choices.intersection(question["exclusive"]):
        raise invalid(question["id"], "Select None or Not sure on its own.")
    return (canonical_json(value), None) if value else (None, "skipped")


def submit(path, token, idempotency_key, payload):
    if not IDEMPOTENCY_PATTERN.fullmatch(idempotency_key):
        raise invalid("Idempotency-Key", "Supply a random version 4 UUID as the Idempotency-Key header.")
    if not isinstance(payload, dict):
        raise invalid("submission", "Send a JSON object for the submission.")
    try:
        payload_hash = digest(canonical_json(payload))
    except (ValueError, RecursionError) as error:
        raise invalid("submission", "Send a supported JSON submission.") from error

    with closing(connect(path)) as db, db:
        # Serialize competing claims before inspecting or changing token state.
        db.execute("BEGIN IMMEDIATE")
        context = get_invitation(db, token)
        receipt = context["submission_id"]
        if receipt is not None:
            if context["idempotency_key"] == idempotency_key:
                if context["payload_hash"] == payload_hash:
                    return 200, {"receipt": receipt, "replayed": True}
                raise SurveyError(409, "idempotency_conflict", "This retry key belongs to a different submission.")
            raise SurveyError(409, "invitation_used", "This invitation has already been used.")

        now = int(time.time())
        require_open(context, now)
        answers = validate_submission(payload, context)
        receipt = store_submission(db, context, now, answers, idempotency_key, payload_hash)
        return 201, {"receipt": receipt, "replayed": False}


def store_submission(db, context, submitted_at, answers, idempotency_key, payload_hash):
    receipt = str(uuid.uuid4())
    db.execute(
        "INSERT INTO submissions VALUES (?, ?, ?, ?, ?, 'accepted')",
        (receipt, context["window_id"], context["version_id"], context["assent_version"], submitted_at),
    )
    db.executemany(
        "INSERT INTO answers VALUES (?, ?, ?, ?)",
        [(receipt, *answer) for answer in answers],
    )
    db.execute(
        "INSERT INTO redemptions VALUES (?, ?, ?, ?)",
        (context["token_hash"], idempotency_key, payload_hash, receipt),
    )
    return receipt


def counts(path):
    with closing(connect(path)) as db, db:
        db.execute("BEGIN")
        return dict(db.execute(
            """SELECT (SELECT count(*) FROM schools) AS schools,
                      (SELECT count(*) FROM survey_windows) AS periods,
                      (SELECT count(*) FROM survey_versions) AS questionnaire_versions,
                      (SELECT count(*) FROM invitations) AS invitations,
                      (SELECT count(*) FROM submissions) AS submissions,
                      (SELECT count(*) FROM answers) AS answers,
                      (SELECT count(*) FROM redemptions) AS consumed_invitations"""
        ).fetchone())
