"""Official public job-board APIs: Greenhouse, Lever, Ashby, SmartRecruiters."""
from __future__ import annotations

import html
import re
from datetime import datetime, timezone

from ..http import Http
from ..models import JobIn
from .base import Source

_TAG = re.compile(r"<[^>]+>")


def html_to_text(s: str | None) -> str:
    if not s:
        return ""
    s = html.unescape(html.unescape(s))  # Greenhouse double-escapes
    s = re.sub(r"(?i)<\s*(br|/p|/li|/div|/h\d)\s*/?>", "\n", s)
    s = re.sub(r"(?i)<\s*li[^>]*>", "\n- ", s)
    s = _TAG.sub("", s)
    s = re.sub(r"[ \t\xa0]+", " ", s)
    return re.sub(r"\n\s*\n+", "\n\n", s).strip()


def parse_dt(v) -> datetime | None:
    if v in (None, ""):
        return None
    if isinstance(v, (int, float)) or (isinstance(v, str) and v.isdigit()):
        return datetime.fromtimestamp(int(v) / 1000, tz=timezone.utc)
    try:
        dt = datetime.fromisoformat(str(v).replace("Z", "+00:00"))
    except ValueError:
        return None
    return dt if dt.tzinfo else None  # a date without a zone is treated as unknown


def _arrangement(v: str | None, remote_flag: bool | None = None) -> str | None:
    s = (v or "").lower()
    if "remote" in s:
        return "remote"
    if "hybrid" in s:
        return "hybrid"
    if "onsite" in s or "on-site" in s or "in office" in s:
        return "onsite"
    if remote_flag:
        return "remote"
    return None


class GreenhouseSource(Source):
    def fetch(self, http: Http) -> list[JobIn]:
        data = http.get_json(f"https://boards-api.greenhouse.io/v1/boards/{self.token}/jobs?content=true")
        return [self.parse(j) for j in data.get("jobs", [])]

    def parse(self, j: dict) -> JobIn:
        meta = {m.get("name", "").lower(): m.get("value") for m in j.get("metadata") or [] if isinstance(m, dict)}
        loc = (j.get("location") or {}).get("name")
        return JobIn(
            source=self.name, source_job_id=str(j["id"]), source_url=j.get("absolute_url"),
            company=j.get("company_name") or self.company, title=j["title"].strip(),
            description=html_to_text(j.get("content")) or j["title"], location=loc,
            work_arrangement=_arrangement(loc),
            employment_type=meta.get("employment type") if isinstance(meta.get("employment type"), str) else None,
            requisition_id=j.get("requisition_id") or None, official_apply_url=j.get("absolute_url"),
            posted_at=parse_dt(j.get("first_published")),
        )


class LeverSource(Source):
    def fetch(self, http: Http) -> list[JobIn]:
        data = http.get_json(f"https://api.lever.co/v0/postings/{self.token}?mode=json")
        return [self.parse(j) for j in data]

    def parse(self, j: dict) -> JobIn:
        cats = j.get("categories") or {}
        parts = [j.get("openingPlain"), j.get("descriptionBodyPlain") or j.get("descriptionPlain")]
        for lst in j.get("lists") or []:
            parts.append(f"{lst.get('text', '')}\n{html_to_text(lst.get('content'))}")
        parts.append(j.get("additionalPlain"))
        desc = "\n\n".join(p for p in parts if p) or j["text"]
        return JobIn(
            source=self.name, source_job_id=j["id"], source_url=j.get("hostedUrl"), company=self.company,
            title=j["text"].strip(), description=desc, location=cats.get("location"),
            work_arrangement=_arrangement(j.get("workplaceType")), employment_type=cats.get("commitment"),
            official_apply_url=j.get("applyUrl") or j.get("hostedUrl"), posted_at=parse_dt(j.get("createdAt")),
        )


class AshbySource(Source):
    def fetch(self, http: Http) -> list[JobIn]:
        data = http.get_json(f"https://api.ashbyhq.com/posting-api/job-board/{self.token}?includeCompensation=true")
        return [self.parse(j) for j in data.get("jobs", []) if j.get("isListed", True)]

    def parse(self, j: dict) -> JobIn:
        locs = [j.get("location")] + [s.get("location") for s in j.get("secondaryLocations") or []]
        locs = [l for l in locs if l]
        return JobIn(
            source=self.name, source_job_id=j["id"], source_url=j.get("jobUrl"), company=self.company,
            title=j["title"].strip(), description=j.get("descriptionPlain") or html_to_text(j.get("descriptionHtml")) or j["title"],
            location="; ".join(locs) or None, work_arrangement=_arrangement(j.get("workplaceType"), j.get("isRemote")),
            employment_type=j.get("employmentType"), official_apply_url=j.get("applyUrl") or j.get("jobUrl"),
            posted_at=parse_dt(j.get("publishedAt")),
        )


class SmartRecruitersSource(Source):
    """Documented Posting API. Lists summaries; descriptions are fetched per new job."""

    def fetch(self, http: Http) -> list[JobIn]:
        jobs, offset = [], 0
        while True:
            data = http.get_json(f"https://api.smartrecruiters.com/v1/companies/{self.token}/postings"
                                 f"?limit=100&offset={offset}&country=us")
            content = data.get("content", [])
            jobs.extend(self.parse(j) for j in content)
            offset += len(content)
            if not content or offset >= data.get("totalFound", 0) or offset >= 1000:
                return jobs

    def parse(self, j: dict) -> JobIn:
        loc = j.get("location") or {}
        loc_s = ", ".join(x for x in (loc.get("city"), loc.get("region"), loc.get("country")) if x) or None
        url = f"https://jobs.smartrecruiters.com/{self.token}/{j['id']}"
        return JobIn(
            source=self.name, source_job_id=str(j["id"]), source_url=url, company=self.company,
            title=j["name"].strip(), description=j["name"].strip(),  # full text fetched later for qualified titles
            location=loc_s, work_arrangement="remote" if loc.get("remote") else _arrangement(loc.get("fullLocation")),
            requisition_id=j.get("refNumber"), official_apply_url=url, posted_at=parse_dt(j.get("releasedDate")),
        )
