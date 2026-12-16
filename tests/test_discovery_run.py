from datetime import datetime, timedelta, timezone

from jobpilot import discovery, store
from jobpilot.config import Settings
from jobpilot.http import SourceFailed, SourceRestricted
from jobpilot.sources.base import Source
from conftest import make_job

NOW = datetime.now(timezone.utc)
GOOD = "Build LLM agents and RAG pipelines in Python. Requirements:\n3+ years of experience in machine learning."


class Fake(Source):
    def __init__(self, name, jobs=None, exc=None):
        super().__init__(name=name, company="X", kind="fake", token=name)
        self.jobs, self.exc, self.calls = jobs or [], exc, 0

    def fetch(self, http):
        self.calls += 1
        if self.exc:
            raise self.exc
        return self.jobs


def settings(tmp_path):
    s = Settings(data_dir=tmp_path / "data")
    s.run.paused = False
    return s


def test_run_end_to_end(conn, tmp_path):
    jobs = [
        make_job(source="greenhouse:a", source_job_id="1", title="AI Engineer", description=GOOD, posted_at=NOW),
        make_job(source="greenhouse:a", source_job_id="2", title="ML Engineer", posted_at=NOW, official_apply_url=None,
                 description=GOOD.replace("3+", "8+")),
        make_job(source="greenhouse:a", source_job_id="3", title="Recruiter", description=GOOD, official_apply_url=None),
        make_job(source="greenhouse:a", source_job_id="4", title="AI Engineer", description=GOOD, official_apply_url=None,
                 posted_at=NOW - timedelta(days=60)),
    ]
    r = discovery.run(conn, settings(tmp_path), [Fake("greenhouse:a", jobs)])
    assert r.ok and len(r.new_jobs) == 2 and len(r.qualified) == 1
    assert r.sources["greenhouse:a"]["prefiltered"] == 2
    q = store.get_job(conn, r.qualified[0])
    assert q["status"] == "QUALIFIED" and q["rank_key"] and q["rank_explanation"]
    # Second run: nothing new, no duplicates.
    r2 = discovery.run(conn, settings(tmp_path), [Fake("greenhouse:a", jobs)])
    assert r2.new_jobs == []
    assert conn.execute("SELECT COUNT(*) FROM jobs").fetchone()[0] == 2


def test_source_failures_are_independent(conn, tmp_path):
    good = Fake("ashby:b", [make_job(source="ashby:b", source_job_id="9", title="AI Engineer", description=GOOD)])
    blocked = Fake("amazon:amazon", exc=SourceRestricted("HTTP 403"))
    broken = Fake("lever:c", exc=SourceFailed("timeout"))
    r = discovery.run(conn, settings(tmp_path), [blocked, broken, good])
    assert r.sources["amazon:amazon"]["outcome"] == "restricted"
    assert r.sources["lever:c"]["outcome"] == "failed"
    assert r.sources["ashby:b"]["outcome"] == "ok" and len(r.qualified) == 1
    outcomes = dict(conn.execute("SELECT source, outcome FROM source_runs").fetchall())
    assert outcomes == {"amazon:amazon": "restricted", "lever:c": "failed", "ashby:b": "ok"}


def test_overlapping_run_refused(conn, tmp_path):
    store.acquire_lock(conn, discovery.LOCK, "someone-else", ttl=timedelta(minutes=30))
    src = Fake("x")
    r = discovery.run(conn, settings(tmp_path), [src])
    assert not r.ok and "in progress" in r.skipped_reason and src.calls == 0


def test_paused_does_nothing(conn, tmp_path):
    s = settings(tmp_path)
    s.run.paused = True
    src = Fake("x")
    assert discovery.run(conn, s, [src]).skipped_reason == "paused" and src.calls == 0


def test_disabled_source_skipped(conn, tmp_path):
    src = Fake("x")
    src.enabled = False
    discovery.run(conn, settings(tmp_path), [src])
    assert src.calls == 0


def test_eligibility_evidence_stored(conn, tmp_path):
    job = make_job(source="greenhouse:a", source_job_id="7", title="AI Engineer", official_apply_url=None,
                   description=GOOD + " We will not sponsor visas. We participate in E-Verify.")
    r = discovery.run(conn, settings(tmp_path), [Fake("greenhouse:a", [job])])
    jid = r.qualified[0]
    topics = {t for (t,) in conn.execute("SELECT topic FROM eligibility_evidence WHERE job_id=?", (jid,))}
    assert {"sponsorship", "everify"} <= topics
    assert "no future sponsorship" in store.get_job(conn, jid)["rank_explanation"]
