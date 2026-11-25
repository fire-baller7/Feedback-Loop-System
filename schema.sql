CREATE TABLE IF NOT EXISTS schools (
    id TEXT PRIMARY KEY,
    label TEXT NOT NULL,
    active INTEGER NOT NULL CHECK (active IN (0, 1))
);

CREATE TABLE IF NOT EXISTS survey_versions (
    id TEXT PRIMARY KEY,
    language TEXT NOT NULL,
    notice_version TEXT NOT NULL,
    assent_version TEXT NOT NULL,
    approval_reference TEXT NOT NULL,
    registry_json TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS survey_windows (
    id TEXT PRIMARY KEY,
    school_id TEXT NOT NULL REFERENCES schools(id),
    version_id TEXT NOT NULL REFERENCES survey_versions(id),
    label TEXT NOT NULL,
    opens_at INTEGER NOT NULL,
    closes_at INTEGER NOT NULL CHECK (closes_at > opens_at),
    status TEXT NOT NULL CHECK (status IN ('open', 'paused', 'closed')),
    UNIQUE (id, version_id)
);

CREATE TABLE IF NOT EXISTS invitations (
    token_hash TEXT PRIMARY KEY,
    window_id TEXT NOT NULL REFERENCES survey_windows(id),
    expires_at INTEGER NOT NULL
);

CREATE TABLE IF NOT EXISTS submissions (
    id TEXT PRIMARY KEY,
    window_id TEXT NOT NULL,
    version_id TEXT NOT NULL,
    assent_version TEXT NOT NULL,
    submitted_at INTEGER NOT NULL,
    status TEXT NOT NULL CHECK (status = 'accepted'),
    FOREIGN KEY (window_id, version_id) REFERENCES survey_windows(id, version_id)
);

CREATE TABLE IF NOT EXISTS answers (
    submission_id TEXT NOT NULL REFERENCES submissions(id),
    question_id TEXT NOT NULL,
    value_json TEXT,
    missing_reason TEXT,
    PRIMARY KEY (submission_id, question_id),
    CHECK ((value_json IS NULL) != (missing_reason IS NULL)),
    CHECK (missing_reason IN ('skipped', 'not_applicable', 'not_sure', 'prefer_not_to_answer'))
);

-- The redemption row is the token's consumed state and its retry record.
CREATE TABLE IF NOT EXISTS redemptions (
    token_hash TEXT PRIMARY KEY REFERENCES invitations(token_hash),
    idempotency_key TEXT NOT NULL,
    payload_hash TEXT NOT NULL,
    submission_id TEXT NOT NULL UNIQUE REFERENCES submissions(id)
);

CREATE TRIGGER IF NOT EXISTS freeze_survey_version_update
BEFORE UPDATE ON survey_versions
WHEN EXISTS (SELECT 1 FROM survey_windows WHERE version_id = OLD.id)
BEGIN
    SELECT RAISE(ABORT, 'Survey version is assigned to a window');
END;

CREATE TRIGGER IF NOT EXISTS freeze_survey_window_scope
BEFORE UPDATE OF school_id, version_id ON survey_windows
WHEN NEW.school_id != OLD.school_id OR NEW.version_id != OLD.version_id
BEGIN
    SELECT RAISE(ABORT, 'Survey window scope is fixed');
END;

CREATE TABLE IF NOT EXISTS administrators (
    username TEXT PRIMARY KEY,
    password_salt BLOB NOT NULL,
    password_hash BLOB NOT NULL
);

CREATE TABLE IF NOT EXISTS administrator_schools (
    username TEXT NOT NULL REFERENCES administrators(username) ON DELETE CASCADE,
    school_id TEXT NOT NULL REFERENCES schools(id) ON DELETE CASCADE,
    PRIMARY KEY (username, school_id)
);

CREATE TABLE IF NOT EXISTS administrator_sessions (
    token_hash TEXT PRIMARY KEY,
    username TEXT NOT NULL REFERENCES administrators(username) ON DELETE CASCADE,
    expires_at INTEGER NOT NULL
);

CREATE INDEX IF NOT EXISTS administrator_sessions_by_user ON administrator_sessions (username);
CREATE INDEX IF NOT EXISTS submissions_by_window ON submissions (window_id);

CREATE TABLE IF NOT EXISTS synthetic_dashboard_submissions (
    submission_id TEXT PRIMARY KEY REFERENCES submissions(id)
);

CREATE TABLE IF NOT EXISTS stakeholder_demo (
    id INTEGER PRIMARY KEY CHECK (id = 1)
);

CREATE TABLE IF NOT EXISTS administrator_reviewers (
    username TEXT NOT NULL,
    school_id TEXT NOT NULL,
    PRIMARY KEY (username, school_id),
    FOREIGN KEY (username, school_id) REFERENCES administrator_schools(username, school_id) ON DELETE CASCADE
);

CREATE TABLE IF NOT EXISTS report_versions (
    id TEXT PRIMARY KEY,
    window_id TEXT NOT NULL REFERENCES survey_windows(id),
    finding_id TEXT NOT NULL,
    finding_json TEXT NOT NULL,
    privacy_minimum INTEGER NOT NULL CHECK (privacy_minimum >= 2),
    drafted_by TEXT NOT NULL REFERENCES administrators(username),
    drafted_at INTEGER NOT NULL,
    approved_by TEXT REFERENCES administrators(username),
    approved_at INTEGER,
    CHECK ((approved_by IS NULL) = (approved_at IS NULL)),
    CHECK (approved_by != drafted_by),
    UNIQUE (id, finding_id)
);

CREATE TABLE IF NOT EXISTS report_generation_runs (
    id TEXT PRIMARY KEY,
    window_id TEXT NOT NULL REFERENCES survey_windows(id),
    requested_by TEXT NOT NULL REFERENCES administrators(username),
    recorded_at INTEGER NOT NULL,
    mode TEXT NOT NULL CHECK (mode IN ('demo', 'anthropic')),
    model TEXT NOT NULL,
    contract TEXT NOT NULL,
    prompt_hash TEXT NOT NULL,
    outcome TEXT NOT NULL,
    report_id TEXT UNIQUE REFERENCES report_versions(id),
    input_json TEXT,
    draft_json TEXT,
    CHECK (
        (outcome = 'accepted' AND report_id IS NOT NULL AND input_json IS NOT NULL AND draft_json IS NOT NULL)
        OR (outcome != 'accepted' AND report_id IS NULL AND input_json IS NULL AND draft_json IS NULL)
    )
);

CREATE TRIGGER IF NOT EXISTS freeze_generated_report
BEFORE UPDATE ON report_generation_runs
BEGIN
    SELECT RAISE(ABORT, 'Report generation runs are fixed');
END;

CREATE TRIGGER IF NOT EXISTS freeze_report_finding
BEFORE UPDATE OF id, window_id, finding_id, finding_json, privacy_minimum, drafted_by, drafted_at ON report_versions
BEGIN
    SELECT RAISE(ABORT, 'Report version findings are fixed');
END;

CREATE TRIGGER IF NOT EXISTS freeze_report_approval
BEFORE UPDATE OF approved_by, approved_at ON report_versions
WHEN OLD.approved_by IS NOT NULL
BEGIN
    SELECT RAISE(ABORT, 'Report version is approved');
END;

CREATE TABLE IF NOT EXISTS actions (
    id TEXT PRIMARY KEY,
    report_id TEXT NOT NULL,
    finding_id TEXT NOT NULL,
    agreed_action TEXT NOT NULL,
    owner TEXT NOT NULL REFERENCES administrators(username),
    due_date TEXT NOT NULL,
    created_by TEXT NOT NULL REFERENCES administrators(username),
    UNIQUE (report_id, finding_id),
    FOREIGN KEY (report_id, finding_id) REFERENCES report_versions(id, finding_id)
);

CREATE TABLE IF NOT EXISTS action_events (
    id INTEGER PRIMARY KEY,
    action_id TEXT NOT NULL REFERENCES actions(id),
    state TEXT NOT NULL CHECK (state IN ('agreed', 'in_progress', 'completed', 'verified')),
    actor TEXT NOT NULL REFERENCES administrators(username),
    recorded_at INTEGER NOT NULL,
    note TEXT NOT NULL
);

CREATE INDEX IF NOT EXISTS report_versions_by_window ON report_versions(window_id);
CREATE INDEX IF NOT EXISTS action_events_by_action ON action_events(action_id, id);

CREATE TABLE IF NOT EXISTS student_update_revisions (
    action_id TEXT NOT NULL REFERENCES actions(id),
    revision INTEGER NOT NULL CHECK (revision > 0),
    what_students_raised TEXT NOT NULL,
    what_school_did TEXT NOT NULL,
    next_update_date TEXT NOT NULL,
    edited_by TEXT NOT NULL REFERENCES administrators(username),
    edited_at INTEGER NOT NULL,
    approved_by TEXT REFERENCES administrators(username),
    approved_at INTEGER,
    PRIMARY KEY (action_id, revision),
    CHECK ((approved_by IS NULL) = (approved_at IS NULL)),
    CHECK (approved_by != edited_by)
);

CREATE TRIGGER IF NOT EXISTS freeze_student_update_content
BEFORE UPDATE OF action_id, revision, what_students_raised, what_school_did,
                 next_update_date, edited_by, edited_at ON student_update_revisions
BEGIN
    SELECT RAISE(ABORT, 'Student update revision wording is fixed');
END;

CREATE TRIGGER IF NOT EXISTS freeze_student_update_approval
BEFORE UPDATE OF approved_by, approved_at ON student_update_revisions
WHEN OLD.approved_by IS NOT NULL
BEGIN
    SELECT RAISE(ABORT, 'Student update revision is approved');
END;
