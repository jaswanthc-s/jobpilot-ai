from datetime import datetime, timezone

import pytest
from pydantic import ValidationError

from jobpilot import store
from jobpilot.db import connect
from conftest import make_job


def test_schema_version_and_restart_persistence(tmp_path):
    path = tmp_path / "jp.db"
    c = connect(path)
    jid = store.insert_job(c, make_job())
    c.close()
    c2 = connect(path)  # simulated restart
    from jobpilot.db import MIGRATIONS
    assert c2.execute("PRAGMA user_version").fetchone()[0] == len(MIGRATIONS)
    assert store.get_job(c2, jid)["status"] == "DISCOVERED"


def test_job_ids_are_sequential_per_day(conn):
    d = datetime(2026, 12, 15, 10, tzinfo=timezone.utc)
    a = store.insert_job(conn, make_job(source_job_id="1"), when=d)
    b = store.insert_job(conn, make_job(source_job_id="2"), when=d)
    c = store.insert_job(conn, make_job(source_job_id="3"), when=datetime(2026, 12, 16, tzinfo=timezone.utc))
    assert (a, b, c) == ("JOB-20261215-0001", "JOB-20261215-0002", "JOB-20261216-0001")


def test_unknowns_stay_unknown(conn):
    jid = store.insert_job(conn, make_job())
    job = store.get_job(conn, jid)
    assert job["posted_at"] is None
    assert job["applicant_count"] is None
    assert job["opt_status"] == "unknown"
    assert job["first_discovered_at"]


def test_canonical_url_strips_tracking(conn):
    jid = store.insert_job(conn, make_job())
    assert store.get_job(conn, jid)["canonical_apply_url"] == "https://boards.greenhouse.io/acme/jobs/1"


def test_naive_posted_at_rejected():
    with pytest.raises(ValidationError):
        make_job(posted_at=datetime(2026, 12, 15, 9))


def test_failed_transaction_rolls_back(conn):
    before = conn.execute("SELECT COUNT(*) FROM jobs").fetchone()[0]
    with pytest.raises(Exception):
        store.insert_job(conn, make_job(applicant_count=-1))  # rejected by validation
    assert conn.execute("SELECT COUNT(*) FROM jobs").fetchone()[0] == before


def test_status_check_constraint(conn):
    import sqlite3
    jid = store.insert_job(conn, make_job())
    with pytest.raises(sqlite3.IntegrityError):
        conn.execute("UPDATE jobs SET status='MADE_UP' WHERE id=?", (jid,))


def test_source_reference_dedup(conn):
    jid = store.insert_job(conn, make_job())
    assert store.add_source(conn, jid, "linkedin", "4100", "https://www.linkedin.com/jobs/view/4100")
    assert not store.add_source(conn, jid, "linkedin", "4100", None)


def test_no_secret_columns(conn):
    cols = {r[1] for r in conn.execute("PRAGMA table_info(portal_accounts)")}
    assert not cols & {"password", "token", "otp", "cookie", "session"}
