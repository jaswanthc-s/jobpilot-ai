"""Assisted-apply lifecycle, inbox matching, and the scheduled run."""
import json
from datetime import datetime, timezone

import pytest

from jobpilot import apply as ap, inbox, resume_pipeline as rp, scheduler, store
from jobpilot.email_inbox import Message, classify
from jobpilot.states import Status
from test_resume import _ev, setup, spec_from_facts, profile  # noqa: F401  (fixtures)


@pytest.fixture
def approved(conn, setup, profile):  # noqa: F811
    settings, jid = setup
    rp.build(conn, settings, jid, spec_from_facts(profile))
    rp.evaluate(conn, settings, jid, 1, _ev(90))
    return settings, jid


def msg(subject, body="", domain="greenhouse-mail.io", when=None):
    return Message("1", f"no-reply@{domain}", domain, subject, when or datetime(2026, 12, 16, tzinfo=timezone.utc),
                   classify(domain, subject, body), body)


def test_pack_has_upload_and_gates(conn, approved):
    settings, jid = approved
    ap.start(conn, settings, jid)
    p = ap.pack(conn, settings, jid)
    assert p["upload"]["ok"] and p["upload"]["path"].endswith("Alex_AcmeAIInc.pdf")
    assert p["applicant"]["email"] == "apply@example.com"  # application email, not the resume email
    assert any("OPT" in g for g in p["gates"]) and any("Submit" in g for g in p["gates"])


def test_start_submit_unconfirmed_then_email_confirms(conn, approved):
    settings, jid = approved
    ap.start(conn, settings, jid)
    with pytest.raises(store.DuplicateSubmissionError):
        store.start_application(conn, jid, "x")
    r = ap.submitted(conn, settings, jid, None)
    assert r["status"] == Status.SUBMISSION_UNCONFIRMED and r["submitted_copy"]
    rep = inbox.process(conn, [msg("Thank you for applying to Acme AI", "We have received your application")])
    assert rep.matched == [{"job_id": jid, "category": "confirmation", "action": "marked_applied"}]
    assert store.get_job(conn, jid)["status"] == "APPLIED"
    # the same email is never processed twice
    assert inbox.process(conn, [msg("Thank you for applying to Acme AI", "We have received your application")]).new == 0


def test_stop_opens_blocker_and_can_resume(conn, approved):
    settings, jid = approved
    ap.start(conn, settings, jid)
    r = ap.stop(conn, jid, "Portal asks for a login", "verification")
    assert r["status"] == Status.NEEDS_VERIFICATION
    again = ap.start(conn, settings, jid)
    assert again["application_id"] != 0


def test_interview_and_rejection_are_flagged_not_applied(conn, approved):
    settings, jid = approved
    ap.start(conn, settings, jid)
    ap.submitted(conn, settings, jid, "confirmation page")
    inbox.process(conn, [msg("Acme AI: schedule a phone screen", "We'd like to set up an interview.")])
    inbox.process(conn, [msg("Your Acme AI application", "Unfortunately we will not move forward.",
                             when=datetime(2026, 12, 17, tzinfo=timezone.utc))])
    kinds = [r["message"] for r in conn.execute("SELECT message FROM blockers WHERE job_id=?", (jid,))]
    assert any("interview" in k for k in kinds) and any("rejection" in k for k in kinds)
    assert store.get_job(conn, jid)["status"] == "APPLIED"


def test_verification_subject_never_stored_and_unmatched_ignored(conn, approved):
    inbox.process(conn, [msg("Your verification code is 482913"), msg("Thanks for applying to Globex")])
    rows = conn.execute("SELECT category, subject_redacted FROM email_events").fetchall()
    assert ("verification", None) in [tuple(r) for r in rows]
    assert all("482913" not in (r["subject_redacted"] or "") for r in rows)


def test_question_goes_to_input_center(conn, approved):
    _, jid = approved
    r = ap.open_question(conn, jid, "Are you willing to work onsite 3 days a week?", ["Yes", "No"])
    row = conn.execute("SELECT * FROM blockers WHERE id=?", (r["blocker_id"],)).fetchone()
    assert "onsite" in row["message"] and json.loads(row["context_json"])["choices"] == ["Yes", "No"]


def test_scheduled_run_isolates_failures(conn, approved):
    settings, _ = approved

    def broken_mail():
        raise OSError("imap down")

    out = scheduler.run(conn, settings, sources=[], fetch_mail=broken_mail)
    assert out["discovery"]["ok"] and out["inbox"]["ok"] is False and out["backup"]["skipped"]
    assert not out["ok"] and (settings.data_dir / "logs" / "runs.jsonl").exists()
