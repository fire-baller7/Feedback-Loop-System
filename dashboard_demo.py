import secrets
import time
import uuid
from contextlib import closing

import survey
from questionnaire import VERSION


DEMO_SCHOOLS = (
    ("acacia-demo", "Acacia Demonstration School", 30),
    ("baobab-demo", "Baobab Demonstration School", 6),
)


def demo_answers(index):
    if index >= 20:
        return {}
    answers = {
        f"Q{number:02}": min(5, max(1, 3 + (number % 5 - 2) + (index % 3 - 1)))
        for number in range(3, 17)
    }
    answers["Q01"] = 3 if index % 2 == 0 else 5
    answers["Q02"] = 4 if index < 8 else "not_sure"
    answers["Q17"] = ["learning_materials"]
    return answers


def seed(path):
    with closing(survey.connect(path)) as db, db:
        db.execute("BEGIN IMMEDIATE")
        version = db.execute("SELECT * FROM survey_versions WHERE id = ?", (VERSION,)).fetchone()
        closed = int(time.time()) - 86400
        opened = closed - 7 * 86400
        for school_id, label, total in DEMO_SCHOOLS:
            period_id = f"{school_id}-pilot"
            db.execute("INSERT OR IGNORE INTO schools VALUES (?, ?, 1)", (school_id, label))
            inserted = db.execute(
                """INSERT OR IGNORE INTO survey_windows
                   VALUES (?, ?, ?, 'Synthetic dashboard pilot', ?, ?, 'closed')""",
                (period_id, school_id, VERSION, opened, closed),
            )
            if not inserted.rowcount:
                continue
            for index in range(total):
                token_hash = survey.digest(secrets.token_urlsafe(32))
                db.execute("INSERT INTO invitations VALUES (?, ?, ?)", (token_hash, period_id, closed))
                context = {
                    "token_hash": token_hash, "window_id": period_id, "version_id": VERSION,
                    "assent_version": version["assent_version"], "registry_json": version["registry_json"],
                }
                payload = {
                    "version": VERSION, "assent_version": context["assent_version"],
                    "assent": True, "answers": demo_answers(index),
                }
                survey.store_submission(
                    db, context, opened + index * 3600, survey.validate_submission(payload, context),
                    str(uuid.uuid4()), survey.digest(survey.canonical_json(payload)),
                )
