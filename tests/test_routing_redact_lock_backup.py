import sqlite3
from datetime import timedelta
from pathlib import Path

from jobpilot import store
from jobpilot.backup import run_backup
from jobpilot.config import ROOT, load_settings
from jobpilot.redact import redact
from jobpilot.routing import Router
from conftest import make_job

router = Router.from_file(ROOT / "config" / "model_routing.toml")


def test_deterministic_tasks_use_no_ai():
    assert router.choose("dedup").action == "deterministic"


def test_starts_low_then_escalates_then_stops():
    a1 = router.choose("job_analysis", attempt=1)
    a2 = router.choose("job_analysis", attempt=2, last_failure="validation")
    a3 = router.choose("job_analysis", attempt=3, last_failure="validation")
    a4 = router.choose("job_analysis", attempt=4, last_failure="validation")
    assert (a1.model, a1.effort, a1.action) == ("sonnet", "medium", "run")
    assert (a2.model, a2.effort) == ("sonnet", "medium")
    assert (a3.model, a3.effort, a3.action) == ("sonnet", "high", "escalate")
    assert a4.action == "stop"


def test_simple_tasks_start_on_haiku_low():
    c = router.choose("classify_email")
    assert (c.model, c.effort) == ("haiku", "low")


def test_no_escalation_for_captcha_or_usage_limit():
    for f in ("captcha", "usage_limit", "missing_credentials", "unknown_personal_info"):
        c = router.choose("difficult_browser_flow", attempt=2, last_failure=f)
        assert c.action == "stop" and c.level == 3


def test_high_risk_starts_strong():
    assert router.choose("resume_review", high_risk=True).model == "opus"


def test_redaction():
    s = redact("mail jane.doe@x.com call (214) 555-0101 password: hunter2 token=abc123 Jane Doe",
               extra_values=["Jane Doe"])
    assert "jane.doe" not in s and "555-0101" not in s and "hunter2" not in s and "abc123" not in s
    assert "Jane Doe" not in s


def test_run_lock_prevents_overlap(conn):
    assert store.acquire_lock(conn, "discovery", "run-1")
    assert not store.acquire_lock(conn, "discovery", "run-2")
    store.release_lock(conn, "discovery", "run-1")
    assert store.acquire_lock(conn, "discovery", "run-2")


def test_stale_lock_taken_over(conn):
    assert store.acquire_lock(conn, "discovery", "crashed", ttl=timedelta(seconds=-1))
    assert store.acquire_lock(conn, "discovery", "next")


def test_backup_snapshot_and_files(conn, data_dir, tmp_path):
    store.insert_job(conn, make_job())
    (data_dir / "applications" / "JOB-1_x").mkdir(parents=True)
    (data_dir / "applications" / "JOB-1_x" / "job_description.txt").write_text("desc")
    dest = tmp_path / "drive"
    r = run_backup(conn, data_dir, dest)
    assert r["ok"] and r["files"] == 1
    snap = next((dest / "db").glob("*.db"))
    assert sqlite3.connect(snap).execute("SELECT COUNT(*) FROM jobs").fetchone()[0] == 1


def test_failed_backup_leaves_local_data(conn, data_dir, tmp_path):
    store.insert_job(conn, make_job())
    bad = tmp_path / "file-not-dir"
    bad.write_text("x")
    r = run_backup(conn, data_dir, bad)
    assert not r["ok"]
    assert conn.execute("SELECT COUNT(*) FROM jobs").fetchone()[0] == 1
    assert conn.execute("SELECT ok FROM backups").fetchone()[0] == 0


def test_example_settings_are_safe_by_default():
    s = load_settings(ROOT / "config" / "settings.example.toml")
    assert s.run.dry_run and not s.run.submission_enabled and not s.may_submit
    assert s.search.max_required_years == 5
