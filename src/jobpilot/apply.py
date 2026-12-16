"""Application lifecycle for assisted applying (Claude in Chrome fills, you submit).

`pack` gathers what the form needs; `start`, `submitted`, `stop` move the job and the
application record. Nothing here clicks Submit: in assisted mode you do, or you tell Claude to
in chat after reviewing the filled form.
"""
from __future__ import annotations

import json
from urllib.parse import urlparse

from . import answers, artifacts, store
from .config import Settings
from .db import transaction
from .resume_pipeline import load_profile
from .states import Status
from .util import iso, norm_company


class ApplyError(RuntimeError):
    pass


def _domain(url: str | None) -> str | None:
    return urlparse(url or "").netloc.lower() or None


def pack(conn, settings: Settings, job_id: str) -> dict:
    job = store.get_job(conn, job_id)
    if job is None:
        raise ApplyError(f"unknown job {job_id}")
    prof = load_profile(settings)
    chk = artifacts.upload_check(conn, settings.data_dir, job_id) if Status(job["status"]) in (
        Status.READY_TO_APPLY, Status.APPLYING) else None
    domain = _domain(job["official_apply_url"])
    acct = conn.execute("SELECT portal_domain, ats_type, login_email, status, credential_location FROM portal_accounts "
                        "WHERE portal_domain=?", (domain,)).fetchone() if domain else None
    saved = conn.execute("SELECT scope, scope_key, question_key, answer, category, approved_at FROM approved_answers "
                         "WHERE scope='global' OR (scope='employer' AND scope_key=?) OR (scope='job' AND scope_key=?)",
                         (norm_company(job["company"]), job_id)).fetchall()
    wa = prof.work_authorization
    cur = prof.employment[0] if prof.employment else None
    gates = []
    if job["opt_status"] != "accepted":
        gates.append("OPT/STEM OPT acceptance not confirmed for this job: stop before Submit and ask the owner")
    if not settings.may_submit:
        gates.append("submission switch is off: the owner clicks Submit")
    return {
        "job": {"id": job_id, "company": job["company"], "title": job["title"], "status": job["status"],
                "apply_url": job["official_apply_url"], "portal_domain": domain},
        "upload": {"ok": bool(chk and chk.ok), "path": str(chk.path) if chk and chk.ok else None,
                   "sha256": chk.sha256 if chk else None,
                   "problems": chk.problems if chk else [f"job is {job['status']}; run `jobpilot apply start` first"]},
        "applicant": {
            "legal_name": prof.legal_name, "preferred_name": prof.preferred_name,
            "email": prof.email, "phone": prof.phone, "location": prof.address,
            "linkedin_url": str(prof.linkedin_url) if prof.linkedin_url else None,
            "github_url": str(prof.github_url) if prof.github_url else None,
            "portfolio_url": str(prof.portfolio_url) if prof.portfolio_url else None,
            "current_employer": cur.employer if cur else None, "current_title": cur.title if cur else None,
            "education": [e.model_dump(mode="json") for e in prof.education],
            "work_authorization": {"status": wa.status.value, "verified": wa.verified,
                                   "ead_valid_until": str(wa.ead_valid_until) if wa.ead_valid_until else None,
                                   "requires_future_sponsorship": wa.requires_future_sponsorship, "notes": wa.notes},
            "relocation": prof.relocation, "salary_expectation": prof.salary_expectation,
            "availability": prof.availability,
        },
        "saved_answers": [dict(r) for r in saved],
        "portal_account": dict(acct) if acct else None,
        "gates": gates,
        "may_submit": settings.may_submit,
    }


def start(conn, settings: Settings, job_id: str) -> dict:
    job = store.get_job(conn, job_id)
    if job is None:
        raise ApplyError(f"unknown job {job_id}")
    if Status(job["status"]) == Status.RESUME_APPROVED:
        store.transition(conn, job_id, Status.READY_TO_APPLY, actor="apply-job")
    elif Status(job["status"]) in (Status.NEEDS_INPUT, Status.NEEDS_VERIFICATION, Status.NEEDS_APPROVAL,
                                     Status.BLOCKED, Status.FAILED):
        store.transition(conn, job_id, Status.READY_TO_APPLY, actor="apply-job", evidence="resuming application")
    chk = artifacts.upload_check(conn, settings.data_dir, job_id)
    if not chk.ok:
        raise ApplyError("upload check failed: " + "; ".join(chk.problems))
    store.transition(conn, job_id, Status.APPLYING, actor="apply-job", expected=Status.READY_TO_APPLY)
    app_id = store.start_application(conn, job_id, _domain(job["official_apply_url"]))
    return {"job_id": job_id, "application_id": app_id, "upload_path": str(chk.path), "sha256": chk.sha256}


def _live_app(conn, job_id: str):
    row = conn.execute("SELECT * FROM applications WHERE job_id=? AND status='in_progress'", (job_id,)).fetchone()
    if row is None:
        raise ApplyError(f"{job_id} has no application in progress")
    return row


def submitted(conn, settings: Settings, job_id: str, evidence: str | None) -> dict:
    """Record a Submit click. With evidence (confirmation page or email) -> APPLIED, else SUBMISSION_UNCONFIRMED."""
    app = _live_app(conn, job_id)
    res = conn.execute("SELECT pdf_path FROM resume_versions WHERE id=?", (app["resume_id"],)).fetchone()
    folder = (settings.data_dir / res["pdf_path"]).parent
    upload = folder / artifacts._manifest(folder).get("upload_file", "approved_resume.pdf")
    copy = None
    if upload.exists() and not (folder / "submitted_resume.pdf").exists():
        copy = artifacts.keep_submitted_copy(settings.data_dir, job_id, upload)
    conf = {"evidence": evidence, "at": iso()} if evidence else None
    status = store.mark_submitted(conn, app["id"], conf)
    return {"job_id": job_id, "status": status, "submitted_copy": str(copy) if copy else None}


STOP_TARGET = {"input": Status.NEEDS_INPUT, "verification": Status.NEEDS_VERIFICATION,
               "approval": Status.NEEDS_APPROVAL, "blocked": Status.BLOCKED, "failed": Status.FAILED}
BLOCKER_KIND = {"input": "question", "verification": "auth", "approval": "approval", "blocked": "technical",
                "failed": "technical"}


def stop(conn, job_id: str, reason: str, kind: str) -> dict:
    """Leave the form without submitting (login, CAPTCHA, unknown answer, owner review, error)."""
    if kind not in STOP_TARGET:
        raise ApplyError(f"kind must be one of {sorted(STOP_TARGET)}")
    app = _live_app(conn, job_id)
    store.end_application(conn, app["id"], "failed" if kind == "failed" else "abandoned")
    status = store.transition(conn, job_id, STOP_TARGET[kind], actor="apply-job", evidence=reason[:500])
    bid = store.open_blocker(conn, job_id, BLOCKER_KIND[kind], reason)
    return {"job_id": job_id, "status": status, "blocker_id": bid}


def open_question(conn, job_id: str, question: str, choices: list[str] | None = None) -> dict:
    job = store.get_job(conn, job_id)
    if job is None:
        raise ApplyError(f"unknown job {job_id}")
    with transaction(conn):
        qid = conn.execute("INSERT INTO screening_questions(job_id, company_norm, question_text, question_key, "
                           "choices_json, created_at) VALUES (?,?,?,?,?,?)",
                           (job_id, norm_company(job["company"]), question, answers.question_key(question),
                            json.dumps(choices) if choices else None, iso())).lastrowid
    bid = store.open_blocker(conn, job_id, "question", f"Application question: {question}",
                             {"question_id": qid, "choices": choices})
    return {"question_id": qid, "blocker_id": bid}
