"""Duplicate submission prevention, resume integrity and unconfirmed recovery."""
import pytest

from jobpilot import artifacts, store
from jobpilot.states import Status
from jobpilot.store import DuplicateSubmissionError
from conftest import MINI_PDF, make_job


def ready_job(conn, data_dir, **kw):
    jid = store.insert_job(conn, make_job(**kw))
    for s in (Status.QUALIFIED, Status.ANALYZED, Status.RESUME_GENERATED):
        store.transition(conn, jid, s)
    rid = artifacts.save_resume_version(conn, data_dir, jid, MINI_PDF + jid.encode())
    artifacts.approve_and_pin(conn, data_dir, rid)
    store.transition(conn, jid, Status.RESUME_APPROVED)
    store.transition(conn, jid, Status.READY_TO_APPLY)
    return jid


def test_upload_check_passes_for_correct_resume(conn, data_dir):
    jid = ready_job(conn, data_dir)
    r = artifacts.upload_check(conn, data_dir, jid)
    assert r.ok, r.problems
    assert jid in str(r.path)


def test_tampered_resume_blocked(conn, data_dir):
    jid = ready_job(conn, data_dir)
    path = artifacts.upload_check(conn, data_dir, jid).path
    path.write_bytes(MINI_PDF + b"edited")
    r = artifacts.upload_check(conn, data_dir, jid)
    assert not r.ok and any("checksum" in p for p in r.problems)


def test_cross_job_resume_mismatch_blocked(conn, data_dir):
    a = ready_job(conn, data_dir, source_job_id="A", company="Alpha")
    b = ready_job(conn, data_dir, source_job_id="B", company="Beta")
    # Point job B's approved resume at job A's file (the "newest download" mistake).
    a_path = conn.execute("SELECT pdf_path FROM resume_versions WHERE job_id=?", (a,)).fetchone()[0]
    conn.execute("UPDATE resume_versions SET pdf_path=? WHERE job_id=?", (a_path, b))
    r = artifacts.upload_check(conn, data_dir, b)
    assert not r.ok and any("outside this job's folder" in p for p in r.problems)


def test_only_one_approved_resume_per_job(conn, data_dir):
    jid = store.insert_job(conn, make_job())
    r1 = artifacts.save_resume_version(conn, data_dir, jid, MINI_PDF + b"1")
    r2 = artifacts.save_resume_version(conn, data_dir, jid, MINI_PDF + b"2")
    store.approve_resume(conn, r1)
    store.approve_resume(conn, r2)
    rows = conn.execute("SELECT id, status FROM resume_versions WHERE job_id=? ORDER BY id", (jid,)).fetchall()
    assert [r["status"] for r in rows] == ["superseded", "approved"]


def test_confirmed_submission_marks_applied(conn, data_dir):
    jid = ready_job(conn, data_dir)
    store.transition(conn, jid, Status.APPLYING)
    app = store.start_application(conn, jid, "boards.greenhouse.io")
    assert store.mark_submitted(conn, app, {"evidence": "Thank-you page, ref GH-42"}) == Status.APPLIED


def test_no_second_application_after_submit(conn, data_dir):
    jid = ready_job(conn, data_dir)
    store.transition(conn, jid, Status.APPLYING)
    app = store.start_application(conn, jid, "x")
    with pytest.raises(DuplicateSubmissionError):
        store.start_application(conn, jid, "x")  # live attempt already open
    store.mark_submitted(conn, app, {"evidence": "ok"})
    assert store.has_submission(conn, jid)
    with pytest.raises(Exception):
        store.transition(conn, jid, Status.APPLYING)  # APPLIED -> APPLYING not allowed


def test_unconfirmed_submission_needs_investigation(conn, data_dir):
    jid = ready_job(conn, data_dir)
    store.transition(conn, jid, Status.APPLYING)
    app = store.start_application(conn, jid, "x")
    assert store.mark_submitted(conn, app, None) == Status.SUBMISSION_UNCONFIRMED
    # Cannot retry directly.
    with pytest.raises(Exception):
        store.transition(conn, jid, Status.APPLYING)
    with pytest.raises(Exception):
        store.transition(conn, jid, Status.READY_TO_APPLY)  # no evidence
    # Investigation finds it was never received: may retry, as a new attempt.
    store.resolve_unconfirmed(conn, jid, submitted=False, evidence="No email in 48h; portal shows draft")
    store.transition(conn, jid, Status.APPLYING)
    app2 = store.start_application(conn, jid, "x")
    assert conn.execute("SELECT attempt FROM applications WHERE id=?", (app2,)).fetchone()[0] == 2


def test_unconfirmed_resolved_as_submitted(conn, data_dir):
    jid = ready_job(conn, data_dir)
    store.transition(conn, jid, Status.APPLYING)
    store.mark_submitted(conn, store.start_application(conn, jid, "x"), None)
    assert store.resolve_unconfirmed(conn, jid, submitted=True, evidence="Confirmation email 12/16") == Status.APPLIED


def test_failed_attempt_can_be_recovered(conn, data_dir):
    jid = ready_job(conn, data_dir)
    store.transition(conn, jid, Status.APPLYING)
    app = store.start_application(conn, jid, "x")
    store.end_application(conn, app, "failed")
    store.transition(conn, jid, Status.FAILED)
    store.transition(conn, jid, Status.READY_TO_APPLY)
    store.transition(conn, jid, Status.APPLYING)
    store.start_application(conn, jid, "x")


def test_submitted_copy_never_overwritten(conn, data_dir):
    jid = ready_job(conn, data_dir)
    path = artifacts.upload_check(conn, data_dir, jid).path
    artifacts.keep_submitted_copy(data_dir, jid, path)
    with pytest.raises(FileExistsError):
        artifacts.keep_submitted_copy(data_dir, jid, path)


def test_stage_for_upload_keeps_only_this_jobs_resume(conn, data_dir):
    a = ready_job(conn, data_dir, source_job_id="A", company="Alpha")
    b = ready_job(conn, data_dir, source_job_id="B", company="Beta")
    ra = artifacts.stage_for_upload(conn, data_dir, a)
    assert ra.ok, ra.problems
    rb = artifacts.stage_for_upload(conn, data_dir, b)
    assert rb.ok, rb.problems
    folder = data_dir / artifacts.UPLOAD_FOLDER
    pdfs = list(folder.glob("*.pdf"))
    assert pdfs == [rb.path]                     # job A's copy was cleared
    assert rb.path.read_bytes().endswith(b.encode())
    assert b in (folder / "FOR_JOB.txt").read_text()


def test_stage_for_upload_refuses_tampered_resume(conn, data_dir):
    jid = ready_job(conn, data_dir)
    artifacts.upload_check(conn, data_dir, jid).path.write_bytes(MINI_PDF + b"edited")
    r = artifacts.stage_for_upload(conn, data_dir, jid)
    assert not r.ok and not list((data_dir / artifacts.UPLOAD_FOLDER).glob("*.pdf"))


def test_stage_for_upload_works_right_after_approval(conn, data_dir):
    jid = store.insert_job(conn, make_job())
    for s in (Status.QUALIFIED, Status.ANALYZED, Status.RESUME_GENERATED):
        store.transition(conn, jid, s)
    rid = artifacts.save_resume_version(conn, data_dir, jid, MINI_PDF)
    artifacts.approve_and_pin(conn, data_dir, rid, "Alex_Acme.pdf")
    store.transition(conn, jid, Status.RESUME_APPROVED)
    r = artifacts.stage_for_upload(conn, data_dir, jid)
    assert r.ok and r.path.name == "Alex_Acme.pdf"
