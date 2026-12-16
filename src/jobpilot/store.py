"""All writes to the database go through these functions.

Each public function runs in a single BEGIN IMMEDIATE transaction, so a crash
leaves either the whole change or none of it.
"""
from __future__ import annotations

import json
import sqlite3
from datetime import datetime, timedelta

from .db import transaction
from .models import JobIn
from .states import SUBMISSION_STATES, Status, TransitionError, check_transition
from .util import canonical_url, iso, norm_company, norm_location, norm_title, now, sha256_text


class DuplicateSubmissionError(RuntimeError):
    pass


# ---------------------------------------------------------------- job ids

def _next_job_id(conn: sqlite3.Connection, when: datetime) -> str:
    day = when.strftime("%Y%m%d")
    conn.execute(
        "INSERT INTO job_id_counters(day, last) VALUES (?, 1) "
        "ON CONFLICT(day) DO UPDATE SET last = last + 1",
        (day,),
    )
    n = conn.execute("SELECT last FROM job_id_counters WHERE day = ?", (day,)).fetchone()[0]
    return f"JOB-{day}-{n:04d}"


# ---------------------------------------------------------------- jobs

def insert_job(conn: sqlite3.Connection, job: JobIn, *, when: datetime | None = None) -> str:
    """Insert a new job record (no dedup here; see jobpilot.dedup)."""
    when = when or now()
    ts = iso(when)
    with transaction(conn):
        job_id = _next_job_id(conn, when)
        conn.execute(
            """INSERT INTO jobs (id, company, company_norm, title, title_norm, location, location_norm,
                   work_arrangement, employment_type, salary_min, salary_max, salary_currency,
                   requisition_id, required_years_min, preferred_years_min, description,
                   description_sha256, official_apply_url, canonical_apply_url, posted_at,
                   first_discovered_at, applicant_count, applicant_count_meaning,
                   work_auth_restrictions, status, status_changed_at, created_at, updated_at)
               VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
            (
                job_id, job.company, norm_company(job.company), job.title, norm_title(job.title),
                job.location, norm_location(job.location), job.work_arrangement, job.employment_type,
                job.salary_min, job.salary_max, job.salary_currency, job.requisition_id,
                job.required_years_min, job.preferred_years_min, job.description,
                sha256_text(job.description), job.official_apply_url, canonical_url(job.official_apply_url),
                iso(job.posted_at) if job.posted_at else None, ts, job.applicant_count,
                job.applicant_count_meaning, job.work_auth_restrictions, Status.DISCOVERED.value,
                ts, ts, ts,
            ),
        )
        _add_source(conn, job_id, job.source, job.source_job_id, job.source_url, ts)
        _event(conn, job_id, None, Status.DISCOVERED, "transition", "system", f"source={job.source}", ts)
    return job_id


def add_source(conn, job_id: str, source: str, source_job_id: str | None, source_url: str | None) -> bool:
    """Attach another source reference to an existing job. Returns False if already known."""
    with transaction(conn):
        return _add_source(conn, job_id, source, source_job_id, source_url, iso())


def _add_source(conn, job_id, source, source_job_id, source_url, ts) -> bool:
    cur = conn.execute(
        "INSERT OR IGNORE INTO job_sources(job_id, source, source_job_id, source_url, seen_at) VALUES (?,?,?,?,?)",
        (job_id, source, source_job_id, source_url, ts),
    )
    return cur.rowcount == 1


def get_job(conn, job_id: str) -> sqlite3.Row | None:
    return conn.execute("SELECT * FROM jobs WHERE id = ?", (job_id,)).fetchone()


def _event(conn, job_id, from_status, to_status, kind, actor, detail, ts=None):
    conn.execute(
        "INSERT INTO job_events(job_id, at, from_status, to_status, kind, actor, detail) VALUES (?,?,?,?,?,?,?)",
        (job_id, ts or iso(), from_status and str(from_status), to_status and str(to_status), kind, actor, detail),
    )


def add_note(conn, job_id: str, detail: str, actor: str = "system") -> None:
    with transaction(conn):
        _event(conn, job_id, None, None, "note", actor, detail)


def transition(conn, job_id: str, target: Status, *, actor: str = "system",
               evidence: str | None = None, expected: Status | None = None) -> Status:
    """Move a job to ``target``. ``expected`` makes the change conditional on the
    current status (optimistic check against concurrent runs)."""
    target = Status(target)
    with transaction(conn):
        row = conn.execute("SELECT status FROM jobs WHERE id = ?", (job_id,)).fetchone()
        if row is None:
            raise KeyError(job_id)
        current = Status(row["status"])
        if expected is not None and current != Status(expected):
            raise TransitionError(f"{job_id} is {current}, expected {expected}")
        check_transition(current, target, evidence)
        _guard(conn, job_id, current, target)
        ts = iso()
        conn.execute(
            "UPDATE jobs SET status = ?, status_changed_at = ?, updated_at = ? WHERE id = ? AND status = ?",
            (target.value, ts, ts, job_id, current.value),
        )
        _event(conn, job_id, current, target, "transition", actor, evidence, ts)
    return target


def _guard(conn, job_id: str, current: Status, target: Status) -> None:
    if target in (Status.RESUME_APPROVED, Status.READY_TO_APPLY, Status.APPLYING):
        if approved_resume(conn, job_id) is None:
            raise TransitionError(f"{job_id}: {target} needs an approved resume")
    if target == Status.APPLYING:
        other = conn.execute(
            "SELECT id FROM applications WHERE job_id = ? AND status IN ('submitted_unconfirmed','confirmed')",
            (job_id,),
        ).fetchone()
        if other:
            raise DuplicateSubmissionError(f"{job_id} already has a submitted application")


# ---------------------------------------------------------------- resumes

def register_resume(conn, job_id: str, pdf_rel_path: str, sha256: str) -> int:
    with transaction(conn):
        v = conn.execute("SELECT COALESCE(MAX(version), 0) + 1 FROM resume_versions WHERE job_id = ?",
                         (job_id,)).fetchone()[0]
        cur = conn.execute(
            "INSERT INTO resume_versions(job_id, version, pdf_path, sha256, status, created_at) "
            "VALUES (?,?,?,?, 'generated', ?)",
            (job_id, v, pdf_rel_path, sha256, iso()),
        )
        return cur.lastrowid


def approve_resume(conn, resume_id: int) -> None:
    with transaction(conn):
        row = conn.execute("SELECT job_id, status FROM resume_versions WHERE id = ?", (resume_id,)).fetchone()
        if row is None:
            raise KeyError(resume_id)
        if row["status"] != "generated":
            raise ValueError(f"resume {resume_id} is {row['status']}, cannot approve")
        conn.execute("UPDATE resume_versions SET status = 'superseded' WHERE job_id = ? AND status = 'approved'",
                     (row["job_id"],))
        conn.execute("UPDATE resume_versions SET status = 'approved', approved_at = ? WHERE id = ?",
                     (iso(), resume_id))
        _event(conn, row["job_id"], None, None, "note", "system", f"resume {resume_id} approved")


def approved_resume(conn, job_id: str) -> sqlite3.Row | None:
    return conn.execute("SELECT * FROM resume_versions WHERE job_id = ? AND status = 'approved'",
                        (job_id,)).fetchone()


# ---------------------------------------------------------------- applications

def start_application(conn, job_id: str, portal_domain: str | None) -> int:
    """Open an application attempt. Refused if any attempt for this job is live,
    unconfirmed or confirmed (also enforced by a unique index)."""
    with transaction(conn):
        job = conn.execute("SELECT status FROM jobs WHERE id = ?", (job_id,)).fetchone()
        if job is None:
            raise KeyError(job_id)
        if Status(job["status"]) != Status.APPLYING:
            raise TransitionError(f"{job_id} must be APPLYING to start an application (is {job['status']})")
        resume = approved_resume(conn, job_id)
        attempt = conn.execute("SELECT COALESCE(MAX(attempt), 0) + 1 FROM applications WHERE job_id = ?",
                               (job_id,)).fetchone()[0]
        try:
            cur = conn.execute(
                "INSERT INTO applications(job_id, attempt, status, resume_id, resume_sha256, portal_domain, started_at) "
                "VALUES (?,?, 'in_progress', ?,?,?,?)",
                (job_id, attempt, resume["id"], resume["sha256"], portal_domain, iso()),
            )
        except sqlite3.IntegrityError as e:
            raise DuplicateSubmissionError(f"{job_id} already has a live or submitted application") from e
        return cur.lastrowid


def mark_submitted(conn, application_id: int, confirmation: dict | None) -> Status:
    """Record a submit click. With reliable confirmation the job becomes APPLIED,
    otherwise SUBMISSION_UNCONFIRMED (never retried until investigated)."""
    with transaction(conn):
        app = conn.execute("SELECT * FROM applications WHERE id = ?", (application_id,)).fetchone()
        if app is None or app["status"] != "in_progress":
            raise ValueError(f"application {application_id} is not in progress")
        confirmed = bool(confirmation and confirmation.get("evidence"))
        conn.execute(
            "UPDATE applications SET status = ?, submitted_at = ?, confirmation_json = ? WHERE id = ?",
            ("confirmed" if confirmed else "submitted_unconfirmed", iso(),
             json.dumps(confirmation) if confirmation else None, application_id),
        )
    target = Status.APPLIED if confirmed else Status.SUBMISSION_UNCONFIRMED
    return transition(conn, app["job_id"], target, evidence=(confirmation or {}).get("evidence"),
                      expected=Status.APPLYING)


def resolve_unconfirmed(conn, job_id: str, *, submitted: bool, evidence: str) -> Status:
    """After investigating (email, portal history), settle an unconfirmed submission."""
    with transaction(conn):
        app = conn.execute(
            "SELECT id FROM applications WHERE job_id = ? AND status = 'submitted_unconfirmed'", (job_id,)
        ).fetchone()
        if app is None:
            raise ValueError(f"{job_id} has no unconfirmed application")
        conn.execute("UPDATE applications SET status = ?, confirmation_json = ? WHERE id = ?",
                     ("confirmed" if submitted else "abandoned", json.dumps({"evidence": evidence}), app["id"]))
    return transition(conn, job_id, Status.APPLIED if submitted else Status.READY_TO_APPLY,
                      evidence=evidence, expected=Status.SUBMISSION_UNCONFIRMED)


def end_application(conn, application_id: int, outcome: str) -> None:
    """Close an in-progress attempt that never reached submit (failed or abandoned)."""
    if outcome not in ("failed", "abandoned"):
        raise ValueError(outcome)
    with transaction(conn):
        conn.execute("UPDATE applications SET status = ? WHERE id = ? AND status = 'in_progress'",
                     (outcome, application_id))


def has_submission(conn, job_id: str) -> bool:
    row = conn.execute("SELECT status FROM jobs WHERE id = ?", (job_id,)).fetchone()
    return bool(row) and Status(row["status"]) in SUBMISSION_STATES


# ---------------------------------------------------------------- blockers

def open_blocker(conn, job_id: str | None, kind: str, message: str, context: dict | None = None) -> int:
    with transaction(conn):
        cur = conn.execute(
            "INSERT INTO blockers(job_id, kind, message, context_json, created_at) VALUES (?,?,?,?,?)",
            (job_id, kind, message, json.dumps(context) if context else None, iso()),
        )
        if job_id:
            _event(conn, job_id, None, None, "blocker", "system", f"{kind}: {message}")
        return cur.lastrowid


def resolve_blocker(conn, blocker_id: int, resolution: str) -> None:
    with transaction(conn):
        conn.execute("UPDATE blockers SET status = 'resolved', resolved_at = ?, resolution = ? "
                     "WHERE id = ? AND status = 'open'", (iso(), resolution, blocker_id))


# ---------------------------------------------------------------- run lock

def acquire_lock(conn, name: str, owner: str, ttl: timedelta = timedelta(hours=1)) -> bool:
    """Prevents overlapping runs. A lock older than ``ttl`` is treated as stale
    (the previous run crashed) and taken over."""
    t = now()
    with transaction(conn):
        row = conn.execute("SELECT owner, expires_at FROM locks WHERE name = ?", (name,)).fetchone()
        if row and row["expires_at"] > iso(t) and row["owner"] != owner:
            return False
        conn.execute(
            "INSERT INTO locks(name, owner, acquired_at, expires_at) VALUES (?,?,?,?) "
            "ON CONFLICT(name) DO UPDATE SET owner = excluded.owner, acquired_at = excluded.acquired_at, "
            "expires_at = excluded.expires_at",
            (name, owner, iso(t), iso(t + ttl)),
        )
        return True


def release_lock(conn, name: str, owner: str) -> None:
    with transaction(conn):
        conn.execute("DELETE FROM locks WHERE name = ? AND owner = ?", (name, owner))


# ---------------------------------------------------------------- discovery results

def record_evaluation(conn, job_id: str, *, opt_status: str, everify_status: str, required_years, preferred_years,
                      rank_key: str | None, rank_explanation: str | None, evidence: list[dict], source_url: str | None) -> None:
    with transaction(conn):
        conn.execute(
            "UPDATE jobs SET opt_status=?, everify_status=?, required_years_min=COALESCE(required_years_min, ?), "
            "preferred_years_min=COALESCE(preferred_years_min, ?), rank_key=?, rank_explanation=?, updated_at=? WHERE id=?",
            (opt_status, everify_status, required_years, preferred_years, rank_key, rank_explanation, iso(), job_id),
        )
        for e in evidence:
            conn.execute(
                "INSERT INTO eligibility_evidence(job_id, topic, finding, quote, source_url, explicit, created_at) "
                "VALUES (?,?,?,?,?,?,?)",
                (job_id, e["topic"], e["finding"], e.get("quote"), source_url, int(e.get("explicit", True)), iso()),
            )


def start_source_run(conn, source: str) -> int:
    with transaction(conn):
        return conn.execute("INSERT INTO source_runs(source, started_at) VALUES (?,?)", (source, iso())).lastrowid


def finish_source_run(conn, run_id: int, outcome: str, found: int = 0, new_jobs: int = 0, error: str | None = None) -> None:
    with transaction(conn):
        conn.execute("UPDATE source_runs SET finished_at=?, outcome=?, found=?, new_jobs=?, error=? WHERE id=?",
                     (iso(), outcome, found, new_jobs, error, run_id))


def set_flag(conn, key: str, value: bool) -> None:
    """Runtime switches set from the dashboard (paused, dry_run, submission_enabled)."""
    if key not in ("paused", "dry_run", "submission_enabled"):
        raise ValueError(key)
    with transaction(conn):
        conn.execute("INSERT INTO settings_kv(key, value, updated_at) VALUES (?,?,?) "
                     "ON CONFLICT(key) DO UPDATE SET value=excluded.value, updated_at=excluded.updated_at",
                     (key, "1" if value else "0", iso()))
