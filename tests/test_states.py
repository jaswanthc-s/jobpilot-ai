import pytest

from jobpilot import store
from jobpilot.states import TRANSITIONS, Status, TransitionError, check_transition
from conftest import make_job


def test_every_status_has_a_rule():
    assert set(TRANSITIONS) == set(Status)
    for targets in TRANSITIONS.values():
        assert targets <= set(Status)


def test_illegal_transition_refused(conn):
    jid = store.insert_job(conn, make_job())
    with pytest.raises(TransitionError):
        store.transition(conn, jid, Status.APPLIED)
    assert store.get_job(conn, jid)["status"] == "DISCOVERED"


def test_terminal_states():
    assert not TRANSITIONS[Status.OFFER] and not TRANSITIONS[Status.REJECTED]


def test_evidence_required_for_applied():
    with pytest.raises(TransitionError):
        check_transition(Status.APPLYING, Status.APPLIED)
    check_transition(Status.APPLYING, Status.APPLIED, evidence="confirmation page #123")


def test_ready_to_apply_needs_approved_resume(conn):
    jid = store.insert_job(conn, make_job())
    for s in (Status.QUALIFIED, Status.ANALYZED, Status.RESUME_GENERATED):
        store.transition(conn, jid, s)
    with pytest.raises(TransitionError):
        store.transition(conn, jid, Status.RESUME_APPROVED)


def test_expected_status_guards_concurrent_runs(conn):
    jid = store.insert_job(conn, make_job())
    store.transition(conn, jid, Status.QUALIFIED, expected=Status.DISCOVERED)
    with pytest.raises(TransitionError):
        store.transition(conn, jid, Status.FILTERED_OUT, expected=Status.DISCOVERED)


def test_events_logged(conn):
    jid = store.insert_job(conn, make_job())
    store.transition(conn, jid, Status.QUALIFIED)
    rows = conn.execute("SELECT from_status, to_status FROM job_events WHERE job_id=? ORDER BY id", (jid,)).fetchall()
    assert [tuple(r) for r in rows] == [(None, "DISCOVERED"), ("DISCOVERED", "QUALIFIED")]
