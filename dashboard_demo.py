import random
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
REHEARSAL_SEED = 20261120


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
    if index % 2 == 0:
        answers["Q17"].append("meals")
    if index % 5 == 0:
        answers["Q17"].append("safety_and_bullying")
    return answers


def seed(path, *, rehearsal=False):
    with closing(survey.connect(path)) as db, db:
        db.execute("BEGIN IMMEDIATE")
        rng = random.Random(REHEARSAL_SEED)
        period_ids = tuple(f"{school_id}-pilot" for school_id, _, _ in DEMO_SCHOOLS)
        if rehearsal and db.execute(
            "SELECT 1 FROM submissions WHERE window_id NOT IN (?, ?) LIMIT 1", period_ids
        ).fetchone():
            raise ValueError("Use a separate database for the 2,000-submission rehearsal.")
        version = db.execute("SELECT * FROM survey_versions WHERE id = ?", (VERSION,)).fetchone()
        closed = int(time.time()) - 86400
        opened = closed - 7 * 86400
        for (school_id, label, preview_total), period_id in zip(DEMO_SCHOOLS, period_ids):
            total = 1994 if rehearsal and school_id == "acacia-demo" else preview_total
            db.execute("INSERT OR IGNORE INTO schools VALUES (?, ?, 1)", (school_id, label))
            inserted = db.execute(
                """INSERT OR IGNORE INTO survey_windows
                   VALUES (?, ?, ?, 'Synthetic dashboard pilot', ?, ?, 'closed')""",
                (period_id, school_id, VERSION, opened, closed),
            )
            if not inserted.rowcount:
                if rehearsal and db.execute(
                    "SELECT count(*) FROM submissions WHERE window_id = ?", (period_id,)
                ).fetchone()[0] != total:
                    raise ValueError("Use a fresh database for the 2,000-submission rehearsal.")
                continue
            profiles = [index % 30 for index in range(total)]
            if rehearsal:
                rng.shuffle(profiles)
            for index, profile in enumerate(profiles):
                token_hash = survey.digest(secrets.token_urlsafe(32))
                db.execute("INSERT INTO invitations VALUES (?, ?, ?)", (token_hash, period_id, closed))
                context = {
                    "token_hash": token_hash, "window_id": period_id, "version_id": VERSION,
                    "assent_version": version["assent_version"], "registry_json": version["registry_json"],
                }
                answers = demo_answers(profile)
                if rehearsal and 8 <= profile < 20:
                    answers["Q02"] = ("not_applicable", "not_sure", "prefer_not_to_answer")[profile % 3]
                    if profile in (17, 19):
                        answers["Q17"] = ["none" if profile == 17 else "not_sure"]
                payload = {
                    "version": VERSION, "assent_version": context["assent_version"],
                    "assent": True, "answers": answers,
                }
                receipt = survey.store_submission(
                    db, context, opened + index, survey.validate_submission(payload, context),
                    str(uuid.uuid4()), survey.digest(survey.canonical_json(payload)),
                )
                db.execute("INSERT INTO synthetic_dashboard_submissions VALUES (?)", (receipt,))
