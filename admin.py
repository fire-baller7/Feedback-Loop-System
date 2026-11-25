import base64
import hashlib
import hmac
import json
import re
import secrets
import time
from collections import Counter, defaultdict, deque
from contextlib import closing
from threading import Lock

import survey


DEFAULT_PRIVACY_MINIMUM = 10
SESSION_SECONDS = 8 * 60 * 60
COOKIE_NAME = "funded_admin"
LOGIN_LIMIT = 8
LOGIN_WINDOW = 60
USERNAME = re.compile(r"[a-z0-9][a-z0-9_.-]{0,63}")


class LoginLimiter:
    def __init__(self):
        self.attempts = deque()
        self.lock = Lock()

    def check(self):
        # Every client of the demo server is on loopback.
        with self.lock:
            now = time.monotonic()
            while self.attempts and self.attempts[0] <= now - LOGIN_WINDOW:
                self.attempts.popleft()
            if len(self.attempts) >= LOGIN_LIMIT:
                raise survey.SurveyError(429, "login_limited", "Too many sign-in attempts. Try again in a minute.")
            self.attempts.append(now)


def password_hash(password, salt):
    return hashlib.pbkdf2_hmac("sha256", password.encode("utf-8"), salt, 600_000)


def configure_account(path, username, password, schools, *, role="staff"):
    if not USERNAME.fullmatch(username):
        raise ValueError("Use 1–64 lowercase letters, digits, dots, underscores or hyphens for the username. Start with a letter or digit.")
    if not 15 <= len(password) <= 128:
        raise ValueError("Use a password from 15 to 128 characters long.")
    if not schools:
        raise ValueError("Assign at least one school.")
    if role not in ("staff", "reviewer"):
        raise ValueError("Choose the staff or reviewer role.")
    salt = secrets.token_bytes(16)
    verifier = password_hash(password, salt)
    with closing(survey.connect(path)) as db, db:
        db.execute("BEGIN IMMEDIATE")
        school_ids = {row["id"] for row in db.execute("SELECT id FROM schools")}
        unknown = set(schools) - school_ids
        if unknown:
            raise ValueError(f"Unknown school ID(s): {', '.join(sorted(unknown))}")
        db.execute(
            """INSERT INTO administrators VALUES (?, ?, ?)
               ON CONFLICT(username) DO UPDATE
               SET password_salt = excluded.password_salt, password_hash = excluded.password_hash""",
            (username, salt, verifier),
        )
        db.execute("DELETE FROM administrator_schools WHERE username = ?", (username,))
        grants = [(username, school_id) for school_id in sorted(set(schools))]
        db.executemany("INSERT INTO administrator_schools VALUES (?, ?)", grants)
        if role == "reviewer":
            db.executemany("INSERT INTO administrator_reviewers VALUES (?, ?)", grants)
        db.execute("DELETE FROM administrator_sessions WHERE username = ?", (username,))


def browser_credential(token, scope):
    if not survey.TOKEN_PATTERN.fullmatch(token):
        return ""
    scoped = hashlib.sha256(f"{scope}:{token}".encode("ascii")).digest()
    return base64.urlsafe_b64encode(scoped).decode("ascii").rstrip("=")


def login(path, payload, previous_token, *, scope=None):
    failure = survey.SurveyError(401, "invalid_credentials", "The username or password is incorrect.")
    if not isinstance(payload, dict) or set(payload) != {"username", "password"}:
        raise failure
    username, password = payload["username"], payload["password"]
    if not isinstance(username, str) or not USERNAME.fullmatch(username):
        raise failure
    if not isinstance(password, str) or not 1 <= len(password) <= 128:
        raise failure
    with closing(survey.connect(path)) as db:
        account = db.execute(
            "SELECT password_salt, password_hash FROM administrators WHERE username = ?", (username,)
        ).fetchone()
        salt, expected = tuple(account) if account else (bytes(16), bytes(32))
        try:
            candidate = password_hash(password, salt)
        except UnicodeEncodeError:
            raise failure from None
        if not hmac.compare_digest(candidate, expected) or account is None:
            raise failure
        token = secrets.token_urlsafe(32)
        credential = token if scope is None else browser_credential(token, scope)
        with db:
            db.execute("BEGIN IMMEDIATE")
            now = int(time.time())
            db.execute("DELETE FROM administrator_sessions WHERE expires_at <= ?", (now,))
            # A concurrent account update must not create a session with stale credentials.
            inserted = db.execute(
                """INSERT INTO administrator_sessions
                   SELECT ?, username, ? FROM administrators
                   WHERE username = ? AND password_salt = ? AND password_hash = ?""",
                (survey.digest(credential), now + SESSION_SECONDS, username, salt, expected),
            )
            if not inserted.rowcount:
                raise failure
            discard_session(db, previous_token)
    return token


def discard_session(db, token):
    if survey.TOKEN_PATTERN.fullmatch(token):
        db.execute("DELETE FROM administrator_sessions WHERE token_hash = ?", (survey.digest(token),))


def logout(path, token):
    with closing(survey.connect(path)) as db:
        discard_session(db, token)


def session_user(db, token):
    if survey.TOKEN_PATTERN.fullmatch(token):
        row = db.execute(
            "SELECT username FROM administrator_sessions WHERE token_hash = ? AND expires_at > ?",
            (survey.digest(token), int(time.time())),
        ).fetchone()
        if row:
            return row["username"]
    raise survey.SurveyError(401, "sign_in_required", "Sign in to view the dashboard.")


def list_schools(path, token):
    with closing(survey.connect(path)) as db, db:
        db.execute("BEGIN")
        username = session_user(db, token)
        schools = {}
        for row in db.execute(
            """SELECT s.id AS school_id, s.label AS school_label, w.id AS period_id, w.label AS period_label
               FROM administrator_schools g JOIN schools s ON s.id = g.school_id
               LEFT JOIN survey_windows w ON w.school_id = s.id
               WHERE g.username = ?
               ORDER BY s.label, s.id, w.opens_at DESC, w.id""",
            (username,),
        ):
            school = schools.setdefault(row["school_id"], {
                "id": row["school_id"], "label": row["school_label"], "periods": [],
            })
            if row["period_id"] is not None:
                school["periods"].append({"id": row["period_id"], "label": row["period_label"]})
    return {"schools": list(schools.values())}


def publishable(count, total, minimum):
    # When total is visible, subtracting this count must not reveal a small remainder.
    return count >= minimum and (total == count or total - count >= minimum)


def rating_metrics(frequencies, total, valid, minimum):
    result = {"valid_ratings": None, "completeness": None, "mean": None, "distribution": None}
    count = sum(frequencies.values())
    if not (publishable(count, total, minimum) and publishable(count, valid, minimum)):
        return result
    result.update(valid_ratings=count, completeness=round(100 * count / total, 1))
    groups = (
        ("Unfavourable", frequencies[1] + frequencies[2]),
        ("Neutral", frequencies[3]),
        ("Favourable", frequencies[4] + frequencies[5]),
    )
    if all(not n or publishable(n, count, minimum) for _, n in groups):
        result["distribution"] = [
            {"label": label, "count": n, "percent": round(100 * n / count, 1)}
            for label, n in groups
        ]
        # An exact mean can reveal a rare rating inside a published group.
        if all(publishable(n, count, minimum) for n in frequencies.values()):
            result["mean"] = round(sum(value * n for value, n in frequencies.items()) / count, 2)
    return result


def priority_metrics(question, frequencies, total, valid, minimum):
    respondents = 0
    selections = Counter()
    exclusive = set(question["exclusive"])
    for stored, frequency in frequencies.items():
        codes = json.loads(stored)
        # Saved priority rows are validated nonempty arrays. Count respondents once.
        respondents += frequency
        for code in codes:
            if code not in exclusive:
                selections[code] += frequency
    if not (publishable(respondents, total, minimum) and publishable(respondents, valid, minimum)):
        return None
    options = [
        {"label": label, "count": selections[code], "percent": round(100 * selections[code] / respondents, 1)}
        for code, label in question["options"]
        if publishable(selections[code], respondents, minimum)
    ]
    return {"respondents": respondents, "options": sorted(options, key=lambda option: -option["count"])}


def authorized_period(db, username, school_id, period_id):
    window = db.execute(
        """SELECT w.id, w.status, w.closes_at, v.id AS questionnaire_version, v.registry_json
           FROM administrator_schools g
           JOIN survey_windows w ON w.school_id = g.school_id
           JOIN survey_versions v ON v.id = w.version_id
           WHERE g.username = ? AND g.school_id = ? AND w.id = ?""",
        (username, school_id, period_id),
    ).fetchone()
    if window is None:
        raise survey.SurveyError(404, "period_unavailable", "This school and survey period are unavailable.")
    return window


def report(path, token, school_id, period_id, minimum):
    with closing(survey.connect(path)) as db, db:
        db.execute("BEGIN")
        window = authorized_period(db, session_user(db, token), school_id, period_id)
        return report_data(db, window, minimum)


def report_data(db, window, minimum):
    closed = survey.period_closed(window)
    result = {
        "version": 3, "minimum": minimum, "closed": closed, "total_submissions": None,
        "valid_responses": None, "questions": [], "priorities": None,
    }
    if not closed:
        return result
    period_id = window["id"]
    counts = db.execute(
        """SELECT count(*) AS total,
                  count(CASE WHEN EXISTS (
                      SELECT 1 FROM answers a WHERE a.submission_id = s.id AND a.value_json IS NOT NULL
                  ) THEN 1 END) AS valid
           FROM submissions s WHERE s.window_id = ? AND s.status = 'accepted'""",
        (period_id,),
    ).fetchone()
    total, valid = counts["total"], counts["valid"]
    if total < minimum:
        return result
    result["total_submissions"] = total
    if publishable(valid, total, minimum):
        result["valid_responses"] = valid
    registry = json.loads(window["registry_json"])
    rating_values = {str(code): code for code, _ in registry["rating_options"] if type(code) is int}
    frequencies = defaultdict(dict)
    for row in db.execute(
        """SELECT a.question_id, a.value_json, count(*) AS frequency
           FROM submissions s JOIN answers a ON a.submission_id = s.id
           WHERE s.window_id = ? AND s.status = 'accepted' AND a.value_json IS NOT NULL
           GROUP BY a.question_id, a.value_json""",
        (period_id,),
    ):
        frequencies[row["question_id"]][row["value_json"]] = row["frequency"]
    for question in registry["questions"]:
        counts_by_value = frequencies[question["id"]]
        if question["kind"] == "rating":
            ratings = Counter({rating_values[value]: n for value, n in counts_by_value.items()
                               if value in rating_values})
            result["questions"].append({
                "id": question["id"], "prompt": question["prompt"],
                **rating_metrics(ratings, total, valid, minimum),
            })
        elif question["kind"] == "priorities":
            result["priorities"] = priority_metrics(question, counts_by_value, total, valid, minimum)
    return result
