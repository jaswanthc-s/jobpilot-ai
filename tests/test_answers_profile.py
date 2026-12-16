from datetime import date

import pytest
from pydantic import ValidationError

from jobpilot import answers
from jobpilot.models import Employment, MasterProfile, WorkAuthorization


def test_scope_precedence(conn):
    q = "Are you willing to relocate?"
    answers.save_answer(conn, question=q, answer="Yes", scope="global")
    answers.save_answer(conn, question=q, answer="Only to Texas", scope="employer", scope_key="Acme, Inc.")
    answers.save_answer(conn, question=q, answer="No", scope="job", scope_key="JOB-1")
    assert answers.lookup(conn, question=q, job_id="JOB-1", company="Acme").answer == "No"
    assert answers.lookup(conn, question=q, job_id="JOB-2", company="ACME Inc").answer == "Only to Texas"
    assert answers.lookup(conn, question=q, job_id="JOB-3", company="Other").answer == "Yes"


def test_question_wording_normalized(conn):
    answers.save_answer(conn, question="Do you have a GitHub profile?", answer="Yes")
    r = answers.lookup(conn, question="do you have a github profile", job_id="J", company="X")
    assert r.answer == "Yes" and not r.needs_confirmation


def test_unknown_question_needs_input(conn):
    r = answers.lookup(conn, question="Have you worked here before?", job_id="J", company="X")
    assert r.answer is None and r.needs_confirmation


def test_sensitive_answer_reconfirmed_on_context_change(conn):
    q = "Desired salary"
    answers.save_answer(conn, question=q, answer="120000", category="compensation", context_note="Dallas onsite")
    assert not answers.lookup(conn, question=q, job_id="J", company="X", context_note="Dallas onsite").needs_confirmation
    assert answers.lookup(conn, question=q, job_id="J", company="X", context_note="SF onsite").needs_confirmation


def test_demographic_never_inferred(conn):
    answers.save_answer(conn, question="Gender", answer="Male", category="demographic")
    assert answers.lookup(conn, question="Gender", job_id="J", company="X").needs_confirmation
    answers.save_answer(conn, question="Veteran status", answer="Decline to answer", category="demographic")
    assert not answers.lookup(conn, question="Veteran status", job_id="J", company="X").needs_confirmation


def test_profile_unverified_work_auth_blocks():
    p = MasterProfile(legal_name="A B", email="a@b.co", phone="1", address="x")
    assert "work_authorization (not verified)" in p.missing_for_applying()


def test_profile_rejects_bad_dates():
    with pytest.raises(ValidationError):
        Employment(employer="X", title="Y", start=date(2025, 1, 1), end=date(2024, 1, 1))
    with pytest.raises(ValidationError):
        WorkAuthorization(ead_valid_from=date(2026, 1, 1), ead_valid_until=date(2025, 1, 1))


def test_profile_rejects_unknown_fields():
    with pytest.raises(ValidationError):
        MasterProfile(ssn="123")


def test_fact_index_ids():
    p = MasterProfile(employment=[Employment(employer="X", title="Y", start=date(2024, 1, 1),
                                             facts=["Built a RAG service", "Cut latency 30%"])])
    assert p.fact_index() == {"emp0.f0": "Built a RAG service", "emp0.f1": "Cut latency 30%"}


def test_owner_standing_demographic_answer_is_reused(conn):
    answers.import_answers(conn, [{"question": "Are you Hispanic or Latino?", "answer": "No", "category": "demographic",
                                   "context_note": answers.OWNER_STANDING + " (2026-12-16)"}])
    r = answers.lookup(conn, question="Are you Hispanic or Latino?", job_id="J", company="Acme")
    assert r.answer == "No" and not r.needs_confirmation
    assert len(answers.list_answers(conn)) == 1
