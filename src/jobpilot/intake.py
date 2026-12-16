"""Manual intake: LinkedIn links and pasted job descriptions. Never fetches linkedin.com."""
from __future__ import annotations

import re
from urllib.parse import parse_qs, urlsplit

from .models import JobIn

LINKEDIN_SEARCHES = [
    "https://www.linkedin.com/jobs/search-results/?keywords=ai%20engineer&geoId=103644278&f_TPR=r26400",
    "https://www.linkedin.com/jobs/search-results/?keywords=ai%20engineer&geoId=104194190&f_TPR=r26400",
]


def linkedin_job_id(url: str) -> str | None:
    parts = urlsplit(url.strip())
    if not parts.netloc.lower().endswith("linkedin.com"):
        return None
    m = re.search(r"/jobs/view/(?:[^/]*-)?(\d{6,})", parts.path)
    if m:
        return m.group(1)
    q = parse_qs(parts.query)
    for key in ("currentJobId", "jobId"):
        if q.get(key) and q[key][0].isdigit():
            return q[key][0]
    return None


def from_linkedin(url: str, *, company: str, title: str, description: str, location: str | None = None,
                  official_apply_url: str | None = None, applicant_count: int | None = None,
                  easy_apply: bool = False) -> JobIn:
    job_id = linkedin_job_id(url)
    if job_id is None:
        raise ValueError(f"not a LinkedIn job link: {url}")
    return JobIn(
        source="linkedin_easy_apply" if easy_apply else "linkedin", source_job_id=job_id,
        source_url=f"https://www.linkedin.com/jobs/view/{job_id}/", company=company, title=title,
        description=description, location=location, official_apply_url=official_apply_url,
        applicant_count=applicant_count, applicant_count_meaning="LinkedIn applicants shown" if applicant_count is not None else None,
    )
