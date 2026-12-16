import pytest

from jobpilot.db import connect
from jobpilot.models import JobIn


@pytest.fixture
def conn(tmp_path):
    c = connect(tmp_path / "data" / "jobpilot.db")
    yield c
    c.close()


@pytest.fixture
def data_dir(tmp_path):
    d = tmp_path / "data"
    d.mkdir(exist_ok=True)
    return d


def make_job(**kw) -> JobIn:
    base = dict(source="manual", source_job_id="1", company="Acme AI, Inc.", title="Sr. ML Engineer",
                description="Build LLM systems.", location="Dallas, TX, United States",
                official_apply_url="https://boards.greenhouse.io/acme/jobs/1?gh_src=abc")
    base.update(kw)
    return JobIn(**base)


MINI_PDF = b"%PDF-1.4\n1 0 obj<<>>endobj\ntrailer<<>>\n%%EOF\n"
