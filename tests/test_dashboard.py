from starlette.testclient import TestClient

from jobpilot import store
from jobpilot.config import Settings
from jobpilot.dashboard import create_app, effective_settings
from jobpilot.db import connect
from conftest import make_job


def client(tmp_path):
    s = Settings(data_dir=tmp_path / "data")
    conn = connect(s.db_path)
    return TestClient(create_app(s, sources_path=tmp_path / "none.toml")), conn, s


def test_pages_render(tmp_path):
    c, conn, _ = client(tmp_path)
    jid = store.insert_job(conn, make_job(title="AI Engineer <script>alert(1)</script>"))
    store.open_blocker(conn, jid, "question", "Are you willing to relocate?")
    for path in ["/", "/jobs", f"/job/{jid}", "/input", "/add", "/settings", "/jobs?q=Acme", "/jobs?status=ALL"]:
        r = c.get(path)
        assert r.status_code == 200, path
    page = c.get(f"/job/{jid}").text
    assert "<script>alert(1)</script>" not in page  # job text is escaped
    assert "Are you willing to relocate?" in c.get("/input").text


def test_search_by_requisition(tmp_path):
    c, conn, _ = client(tmp_path)
    store.insert_job(conn, make_job(requisition_id="REQ-4242"))
    assert "Acme" in c.get("/jobs?q=REQ-4242").text
    assert "Acme" not in c.get("/jobs?q=REQ-9999").text


def test_add_linkedin_job_and_duplicate(tmp_path):
    c, conn, _ = client(tmp_path)
    form = {"url": "https://www.linkedin.com/jobs/view/4123456789/", "company": "Acme", "title": "AI Engineer",
            "location": "Irving, TX", "description": "Build LLM agents. Requirements:\n3+ years of experience in ML.",
            "applicants": "12"}
    r = c.post("/add", data=form, follow_redirects=False)
    assert r.status_code == 303 and "/job/JOB-" in r.headers["location"]
    r2 = c.post("/add", data=form, follow_redirects=False)
    assert "Already%20known" in r2.headers["location"]
    assert conn.execute("SELECT COUNT(*) FROM jobs").fetchone()[0] == 1


def test_bad_link_rejected(tmp_path):
    c, conn, _ = client(tmp_path)
    r = c.post("/add", data={"url": "https://evil.example/jobs/view/1", "company": "X", "title": "AI Engineer",
                             "description": "x"}, follow_redirects=False)
    assert "Not%20added" in r.headers["location"]


def test_flags_override_settings(tmp_path):
    c, conn, s = client(tmp_path)
    c.post("/flags", data={"paused": "1", "dry_run": "0", "submission_enabled": "0"})
    eff = effective_settings(conn, s)
    assert eff.run.paused and not eff.run.dry_run and not eff.may_submit


def test_invalid_status_change_reports_and_changes_nothing(tmp_path):
    c, conn, _ = client(tmp_path)
    jid = store.insert_job(conn, make_job())
    r = c.post(f"/job/{jid}/status", data={"target": "APPLIED"}, follow_redirects=False)
    assert "Not%20changed" in r.headers["location"]
    assert store.get_job(conn, jid)["status"] == "DISCOVERED"


def test_resolve_blocker(tmp_path):
    c, conn, _ = client(tmp_path)
    bid = store.open_blocker(conn, None, "profile", "Need EAD end date")
    c.post(f"/blocker/{bid}", data={"resolution": "2027-01-31"})
    assert conn.execute("SELECT status FROM blockers WHERE id=?", (bid,)).fetchone()[0] == "resolved"


def test_resume_download_checks_folder_and_checksum(tmp_path):
    from jobpilot import artifacts
    from conftest import MINI_PDF
    c, conn, s = client(tmp_path)
    jid = store.insert_job(conn, make_job())
    rid = artifacts.save_resume_version(conn, s.data_dir, jid, MINI_PDF)
    artifacts.approve_and_pin(conn, s.data_dir, rid, "Alex_Acme.pdf")
    r = c.get(f"/job/{jid}/resume/1")
    assert r.status_code == 200 and r.content == MINI_PDF and "Alex_Acme.pdf" in r.headers["content-disposition"]
    assert f"/job/{jid}/resume/1" in c.get(f"/job/{jid}").text
    path = next((s.data_dir / "applications").glob(f"{jid}_*")) / "resume_v1.pdf"
    path.write_bytes(MINI_PDF + b"x")
    assert c.get(f"/job/{jid}/resume/1").status_code == 409
    assert c.get(f"/job/{jid}/resume/9").status_code == 404


def test_ready_to_upload_button_stages_file(tmp_path):
    from jobpilot import artifacts
    from jobpilot.states import Status
    from conftest import MINI_PDF
    c, conn, s = client(tmp_path)
    jid = store.insert_job(conn, make_job())
    for st in (Status.QUALIFIED, Status.ANALYZED, Status.RESUME_GENERATED):
        store.transition(conn, jid, st)
    rid = artifacts.save_resume_version(conn, s.data_dir, jid, MINI_PDF)
    artifacts.approve_and_pin(conn, s.data_dir, rid, "Alex_Acme.pdf")
    store.transition(conn, jid, Status.RESUME_APPROVED)
    assert f"/job/{jid}/ready" in c.get(f"/job/{jid}").text
    r = c.post(f"/job/{jid}/ready", follow_redirects=False)
    assert r.status_code == 303 and "Ready" in r.headers["location"]
    assert (s.data_dir / "upload" / "Alex_Acme.pdf").read_bytes() == MINI_PDF
