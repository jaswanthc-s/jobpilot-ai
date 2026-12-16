"""SQLite schema and connection handling.

SQLite is the single source of truth. WAL mode lets the dashboard read while
a pipeline run writes. Schema versions are tracked with PRAGMA user_version.
"""
from __future__ import annotations

import sqlite3
from contextlib import contextmanager
from pathlib import Path

from .states import Status

_STATUS_LIST = ",".join(f"'{s.value}'" for s in Status)

SCHEMA_V1 = f"""
CREATE TABLE job_id_counters (
    day TEXT PRIMARY KEY,               -- YYYYMMDD
    last INTEGER NOT NULL
);

CREATE TABLE jobs (
    id TEXT PRIMARY KEY,                -- JOB-YYYYMMDD-NNNN
    company TEXT NOT NULL,
    company_norm TEXT NOT NULL,
    title TEXT NOT NULL,
    title_norm TEXT NOT NULL,
    location TEXT,
    location_norm TEXT,
    work_arrangement TEXT CHECK (work_arrangement IN ('remote','hybrid','onsite') OR work_arrangement IS NULL),
    employment_type TEXT,
    salary_min INTEGER,
    salary_max INTEGER,
    salary_currency TEXT,
    requisition_id TEXT,
    required_years_min REAL,            -- NULL = not stated
    preferred_years_min REAL,
    description TEXT NOT NULL,
    description_sha256 TEXT NOT NULL,
    official_apply_url TEXT,
    canonical_apply_url TEXT,
    posted_at TEXT,                     -- NULL = unknown; never guessed
    first_discovered_at TEXT NOT NULL,
    applicant_count INTEGER,            -- NULL = unknown, never 0
    applicant_count_meaning TEXT,
    work_auth_restrictions TEXT,
    opt_status TEXT NOT NULL DEFAULT 'unknown' CHECK (opt_status IN ('accepted','excluded','unknown')),
    everify_status TEXT NOT NULL DEFAULT 'unknown' CHECK (everify_status IN ('yes','no','unknown')),
    i983_status TEXT NOT NULL DEFAULT 'unknown' CHECK (i983_status IN ('yes','no','unknown')),
    rank_key TEXT,
    rank_explanation TEXT,
    status TEXT NOT NULL DEFAULT 'DISCOVERED' CHECK (status IN ({_STATUS_LIST})),
    status_changed_at TEXT NOT NULL,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);
CREATE INDEX jobs_status ON jobs(status);
CREATE INDEX jobs_company_req ON jobs(company_norm, requisition_id);
CREATE INDEX jobs_canonical_url ON jobs(canonical_apply_url);
CREATE INDEX jobs_desc_hash ON jobs(description_sha256);

CREATE TABLE job_sources (
    id INTEGER PRIMARY KEY,
    job_id TEXT NOT NULL REFERENCES jobs(id),
    source TEXT NOT NULL,               -- linkedin, greenhouse, amazon_alert, manual ...
    source_job_id TEXT,
    source_url TEXT,
    seen_at TEXT NOT NULL,
    UNIQUE (source, source_job_id)
);

CREATE TABLE job_events (
    id INTEGER PRIMARY KEY,
    job_id TEXT NOT NULL REFERENCES jobs(id),
    at TEXT NOT NULL,
    from_status TEXT,
    to_status TEXT,
    kind TEXT NOT NULL,                 -- transition, note, blocker, ...
    actor TEXT NOT NULL,                -- system, user, claude:<model>
    detail TEXT
);
CREATE INDEX job_events_job ON job_events(job_id, at);

CREATE TABLE job_analyses (
    id INTEGER PRIMARY KEY,
    job_id TEXT NOT NULL REFERENCES jobs(id),
    description_sha256 TEXT NOT NULL,   -- cache key: unchanged text is never re-analyzed
    analysis_json TEXT NOT NULL,
    model TEXT,
    created_at TEXT NOT NULL,
    UNIQUE (job_id, description_sha256)
);

CREATE TABLE eligibility_evidence (
    id INTEGER PRIMARY KEY,
    job_id TEXT NOT NULL REFERENCES jobs(id),
    topic TEXT NOT NULL CHECK (topic IN ('opt','everify','i983','sponsorship','citizenship','clearance','other')),
    finding TEXT NOT NULL,
    quote TEXT,                         -- exact text from the source
    source_url TEXT,
    explicit INTEGER NOT NULL CHECK (explicit IN (0,1)),  -- 1 = stated by employer, 0 = inferred
    created_at TEXT NOT NULL
);

CREATE TABLE resume_versions (
    id INTEGER PRIMARY KEY,
    job_id TEXT NOT NULL REFERENCES jobs(id),
    version INTEGER NOT NULL,
    pdf_path TEXT NOT NULL,             -- relative to data_dir
    sha256 TEXT NOT NULL,
    status TEXT NOT NULL CHECK (status IN ('generated','approved','rejected','superseded')),
    created_at TEXT NOT NULL,
    approved_at TEXT,
    UNIQUE (job_id, version)
);
-- At most one approved resume per job.
CREATE UNIQUE INDEX resume_one_approved ON resume_versions(job_id) WHERE status = 'approved';

CREATE TABLE resume_evaluations (
    id INTEGER PRIMARY KEY,
    resume_id INTEGER NOT NULL REFERENCES resume_versions(id),
    score REAL,
    decision TEXT NOT NULL CHECK (decision IN ('approve','revise','hold','reject')),
    critical_issues TEXT,
    evaluation_json TEXT NOT NULL,
    model TEXT,
    created_at TEXT NOT NULL
);

CREATE TABLE applications (
    id INTEGER PRIMARY KEY,
    job_id TEXT NOT NULL REFERENCES jobs(id),
    attempt INTEGER NOT NULL,
    status TEXT NOT NULL CHECK (status IN ('in_progress','submitted_unconfirmed','confirmed','abandoned','failed')),
    resume_id INTEGER REFERENCES resume_versions(id),
    resume_sha256 TEXT,
    portal_domain TEXT,
    started_at TEXT NOT NULL,
    submitted_at TEXT,
    confirmation_json TEXT,
    UNIQUE (job_id, attempt)
);
-- Database-level duplicate-submission guard: one live or submitted attempt per job.
CREATE UNIQUE INDEX applications_one_live ON applications(job_id)
    WHERE status IN ('in_progress','submitted_unconfirmed','confirmed');

CREATE TABLE screening_questions (
    id INTEGER PRIMARY KEY,
    job_id TEXT REFERENCES jobs(id),
    company_norm TEXT,
    question_text TEXT NOT NULL,
    question_key TEXT NOT NULL,
    choices_json TEXT,
    required INTEGER NOT NULL DEFAULT 1,
    status TEXT NOT NULL DEFAULT 'open' CHECK (status IN ('open','answered','dismissed')),
    created_at TEXT NOT NULL
);

CREATE TABLE approved_answers (
    id INTEGER PRIMARY KEY,
    scope TEXT NOT NULL CHECK (scope IN ('global','employer','job')),
    scope_key TEXT NOT NULL DEFAULT '',  -- '' for global, company_norm, or job id
    question_key TEXT NOT NULL,
    answer TEXT NOT NULL,
    category TEXT NOT NULL DEFAULT 'general',
    approved_at TEXT NOT NULL,
    context_note TEXT,
    UNIQUE (scope, scope_key, question_key)
);

-- No password, token or code columns, by design.
CREATE TABLE portal_accounts (
    id INTEGER PRIMARY KEY,
    portal_domain TEXT NOT NULL UNIQUE,
    ats_type TEXT,
    login_email TEXT,
    status TEXT NOT NULL CHECK (status IN ('none','exists','pending_verification','active','locked')),
    credential_location TEXT,           -- e.g. "Edge password manager"; never the secret
    updated_at TEXT NOT NULL
);

CREATE TABLE verified_workflows (
    id INTEGER PRIMARY KEY,
    portal_domain TEXT NOT NULL,
    form_fingerprint TEXT NOT NULL,     -- hash of fields + questions + consent text
    approved_by_user INTEGER NOT NULL DEFAULT 0,
    auto_submit_enabled INTEGER NOT NULL DEFAULT 0,
    approved_at TEXT,
    invalidated_at TEXT,
    notes TEXT,
    UNIQUE (portal_domain, form_fingerprint)
);

CREATE TABLE source_runs (
    id INTEGER PRIMARY KEY,
    source TEXT NOT NULL,
    started_at TEXT NOT NULL,
    finished_at TEXT,
    outcome TEXT CHECK (outcome IN ('ok','failed','restricted','skipped') OR outcome IS NULL),
    found INTEGER DEFAULT 0,
    new_jobs INTEGER DEFAULT 0,
    error TEXT
);

CREATE TABLE blockers (
    id INTEGER PRIMARY KEY,
    job_id TEXT REFERENCES jobs(id),
    kind TEXT NOT NULL CHECK (kind IN ('question','profile','auth','eligibility','approval','technical','usage_limit')),
    message TEXT NOT NULL,
    context_json TEXT,
    status TEXT NOT NULL DEFAULT 'open' CHECK (status IN ('open','resolved','dismissed')),
    created_at TEXT NOT NULL,
    resolved_at TEXT,
    resolution TEXT
);

CREATE TABLE backups (
    id INTEGER PRIMARY KEY,
    at TEXT NOT NULL,
    destination TEXT NOT NULL,
    sha256 TEXT,
    ok INTEGER NOT NULL,
    detail TEXT
);

CREATE TABLE ai_tasks (
    id INTEGER PRIMARY KEY,
    job_id TEXT REFERENCES jobs(id),
    task_type TEXT NOT NULL,
    level INTEGER NOT NULL,
    model_requested TEXT,
    effort_requested TEXT,
    model_reported TEXT,                -- what Claude Code actually reported; NULL if not observed
    attempt INTEGER NOT NULL DEFAULT 1,
    outcome TEXT CHECK (outcome IN ('ok','failed','escalated','cache_hit','usage_limit','stopped')),
    detail TEXT,
    at TEXT NOT NULL
);

CREATE TABLE locks (
    name TEXT PRIMARY KEY,
    owner TEXT NOT NULL,
    acquired_at TEXT NOT NULL,
    expires_at TEXT NOT NULL
);

CREATE TABLE settings_kv (
    key TEXT PRIMARY KEY,
    value TEXT NOT NULL,
    updated_at TEXT NOT NULL
);
"""

# v2: processed job-inbox emails (metadata only; no bodies, no codes).
SCHEMA_V2 = """
CREATE TABLE email_events (
    id INTEGER PRIMARY KEY,
    message_key TEXT NOT NULL UNIQUE,   -- sha256 of sender + date + subject; never the raw id
    received_at TEXT,
    sender_domain TEXT,
    category TEXT NOT NULL,
    subject_redacted TEXT,              -- digits replaced, verification subjects dropped
    job_id TEXT REFERENCES jobs(id),
    action TEXT NOT NULL,
    created_at TEXT NOT NULL
);
"""

MIGRATIONS = [SCHEMA_V1, SCHEMA_V2]


def connect(path: str | Path) -> sqlite3.Connection:
    path = Path(path)
    if str(path) != ":memory:":
        path.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(path, isolation_level=None, timeout=30)  # autocommit; we open transactions explicitly
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    conn.execute("PRAGMA busy_timeout = 30000")
    if str(path) != ":memory:":
        conn.execute("PRAGMA journal_mode = WAL")
    migrate(conn)
    return conn


def migrate(conn: sqlite3.Connection) -> int:
    version = conn.execute("PRAGMA user_version").fetchone()[0]
    for i, script in enumerate(MIGRATIONS[version:], start=version + 1):
        with transaction(conn):
            for stmt in _split(script):
                conn.execute(stmt)
            conn.execute(f"PRAGMA user_version = {i}")
    return conn.execute("PRAGMA user_version").fetchone()[0]


def _split(script: str) -> list[str]:
    stmts, buf = [], []
    for line in script.splitlines():
        buf.append(line)
        if line.rstrip().endswith(";") and sqlite3.complete_statement("\n".join(buf)):
            stmts.append("\n".join(buf))
            buf = []
    if "".join(buf).strip():
        stmts.append("\n".join(buf))
    return stmts


@contextmanager
def transaction(conn: sqlite3.Connection):
    """BEGIN IMMEDIATE so two writers never interleave; rolls back on any error."""
    conn.execute("BEGIN IMMEDIATE")
    try:
        yield conn
    except BaseException:
        conn.execute("ROLLBACK")
        raise
    else:
        conn.execute("COMMIT")
