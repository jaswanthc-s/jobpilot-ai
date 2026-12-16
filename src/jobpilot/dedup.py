"""Cross-source duplicate detection, strongest evidence first."""
from __future__ import annotations

import re

from .models import JobIn
from .util import canonical_url, norm_company, norm_location, norm_title

SIMILAR_TEXT = 0.6   # same company/title/location needs this much text overlap
NEAR_IDENTICAL = 0.9


def shingles(text: str, k: int = 5) -> set[str]:
    words = re.findall(r"[a-z0-9]+", (text or "").lower())
    return {" ".join(words[i:i + k]) for i in range(max(1, len(words) - k + 1))}


def similarity(a: str, b: str) -> float:
    sa, sb = shingles(a), shingles(b)
    if not sa or not sb:
        return 0.0
    return len(sa & sb) / len(sa | sb)


def find_duplicate(conn, job: JobIn) -> tuple[str | None, str]:
    """Return (existing job id, reason) or (None, '')."""
    if job.source_job_id:
        row = conn.execute("SELECT job_id FROM job_sources WHERE source=? AND source_job_id=?",
                           (job.source, job.source_job_id)).fetchone()
        if row:
            return row[0], "same source job id"
    company = norm_company(job.company)
    if job.requisition_id:
        row = conn.execute("SELECT id FROM jobs WHERE company_norm=? AND requisition_id=?",
                           (company, job.requisition_id)).fetchone()
        if row:
            return row[0], "same employer requisition id"
    url = canonical_url(job.official_apply_url)
    if url:
        row = conn.execute("SELECT id FROM jobs WHERE canonical_apply_url=?", (url,)).fetchone()
        if row:
            return row[0], "same application URL"
    title, loc = norm_title(job.title), norm_location(job.location)
    candidates = conn.execute(
        "SELECT id, title_norm, location_norm, requisition_id, description FROM jobs WHERE company_norm=?",
        (company,)).fetchall()
    for c in candidates:
        if job.requisition_id and c["requisition_id"] and job.requisition_id != c["requisition_id"]:
            continue  # different requisitions are different vacancies
        sim = similarity(job.description, c["description"])
        if c["title_norm"] == title and (c["location_norm"] == loc or not loc or not c["location_norm"]) and sim >= SIMILAR_TEXT:
            return c["id"], f"same company, title and location; text similarity {sim:.2f}"
        if sim >= NEAR_IDENTICAL and _title_close(title, c["title_norm"]):
            return c["id"], f"near-identical description ({sim:.2f})"
    return None, ""


def _title_close(a: str, b: str) -> bool:
    wa, wb = set(a.split()), set(b.split())
    return bool(wa and wb) and len(wa & wb) / len(wa | wb) >= 0.5
