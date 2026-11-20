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
