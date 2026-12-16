from datetime import datetime, timedelta, timezone

import pytest

from jobpilot import store
from jobpilot.dedup import find_duplicate
from jobpilot.intake import LINKEDIN_SEARCHES, from_linkedin, linkedin_job_id
from jobpilot.ranking import UNKNOWN_BUCKET, freshness_bucket, rank
from conftest import make_job

DESC = "We build retrieval augmented generation systems for banks using Python, LangChain and AWS. " * 5


def test_same_vacancy_two_portals_merges(conn):
    jid = store.insert_job(conn, make_job(source="greenhouse:acme", source_job_id="1", description=DESC,
                                          requisition_id="R-77"))
    other = make_job(source="linkedin", source_job_id="999", description=DESC, requisition_id="R-77",
                     official_apply_url=None)
    assert find_duplicate(conn, other)[0] == jid


def test_canonical_url_match(conn):
    jid = store.insert_job(conn, make_job(official_apply_url="https://boards.greenhouse.io/acme/jobs/1?utm_source=li"))
    dup = make_job(source="linkedin", source_job_id="5", official_apply_url="https://www.boards.greenhouse.io/acme/jobs/1/")
    assert find_duplicate(conn, dup)[0] == jid


def test_different_requisitions_not_merged(conn):
    store.insert_job(conn, make_job(source_job_id="1", requisition_id="R-1", description=DESC, official_apply_url=None))
    other = make_job(source_job_id="2", requisition_id="R-2", description=DESC, official_apply_url=None)
    assert find_duplicate(conn, other)[0] is None


def test_same_title_different_text_not_merged(conn):
    store.insert_job(conn, make_job(source_job_id="1", description=DESC, official_apply_url=None))
    other = make_job(source_job_id="2", official_apply_url=None,
                     description="Computer vision for autonomous trucks using C++ and CUDA on edge devices. " * 5)
    assert find_duplicate(conn, other)[0] is None


def test_title_company_location_with_similar_text_merged(conn):
    jid = store.insert_job(conn, make_job(source_job_id="1", description=DESC, official_apply_url=None))
    other = make_job(source="ashby:acme", source_job_id="x", description=DESC + " Apply now.", official_apply_url=None,
                     company="ACME AI", title="Senior ML Engineer")
    assert find_duplicate(conn, other)[0] == jid


def test_unknown_posting_time_never_fresh():
    assert freshness_bucket(None)[0] == UNKNOWN_BUCKET
    old = datetime.now(timezone.utc) - timedelta(days=30)
    assert freshness_bucket(old)[0] > UNKNOWN_BUCKET


def _rank(**kw):
    base = dict(opt_status="unknown", no_sponsorship=False, posted_at=datetime.now(timezone.utc),
                location_tier=4, location_label="US", description="python", skills=["python"],
                applicant_count=None, direct=True)
    base.update(kw)
    return rank(**base).key


def test_ranking_order():
    t = datetime.now(timezone.utc)
    fresh_tx = _rank(posted_at=t - timedelta(minutes=30), location_tier=2)
    fresh_ca = _rank(posted_at=t - timedelta(minutes=30), location_tier=4)
    older_tx = _rank(posted_at=t - timedelta(hours=5), location_tier=1)
    unknown = _rank(posted_at=None, location_tier=1)
    assert sorted([unknown, older_tx, fresh_ca, fresh_tx]) == [fresh_tx, fresh_ca, older_tx, unknown]


def test_unknown_applicants_after_known():
    assert _rank(applicant_count=150) < _rank(applicant_count=None)
    assert _rank(applicant_count=10) < _rank(applicant_count=150)


def test_opt_accepted_first():
    assert _rank(opt_status="accepted") < _rank() < _rank(no_sponsorship=True)


@pytest.mark.parametrize("url,expected", [
    ("https://www.linkedin.com/jobs/view/4123456789/", "4123456789"),
    ("https://www.linkedin.com/jobs/view/ai-engineer-at-acme-4123456789?trk=x", "4123456789"),
    ("https://www.linkedin.com/jobs/search-results/?currentJobId=4123456789&keywords=ai", "4123456789"),
    ("https://example.com/jobs/view/4123456789", None),
])
def test_linkedin_ids(url, expected):
    assert linkedin_job_id(url) == expected


def test_linkedin_intake_and_searches():
    j = from_linkedin("https://www.linkedin.com/jobs/view/4123456789/", company="Acme", title="AI Engineer",
                      description="x", applicant_count=12)
    assert j.source_job_id == "4123456789" and j.applicant_count == 12
    assert len(LINKEDIN_SEARCHES) == 2
