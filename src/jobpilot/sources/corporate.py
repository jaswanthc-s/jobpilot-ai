"""Corporate portals checked at low rate with your approval (2026-12-16).

These endpoints power each employer's public search page but are not
documented APIs. robots.txt is checked before every request and any block
(403/429/challenge) stops the source for that run. Parsing is defensive:
unknown fields stay None.
"""
from __future__ import annotations

from urllib.parse import quote

from ..http import Http
from ..models import JobIn
from .ats import _arrangement, html_to_text, parse_dt
from .base import Source


class AmazonSource(Source):
    """amazon.jobs search JSON. robots.txt (read 2026-12-16) only blocks /internal."""

    def fetch(self, http: Http) -> list[JobIn]:
        out: list[JobIn] = []
        for kw in self.options.get("keywords", ["machine learning engineer", "ai engineer"]):
            url = ("https://www.amazon.jobs/en/search.json?normalized_country_code%5B%5D=USA"
                   f"&base_query={quote(kw)}&sort=recent&result_limit=50&offset=0")
            data = http.get_json(url, check_robots=True)
            out.extend(self.parse(j) for j in data.get("jobs", []))
        return out

    def parse(self, j: dict) -> JobIn:
        path = j.get("job_path") or ""
        url = f"https://www.amazon.jobs{path}" if path.startswith("/") else (path or None)
        desc = "\n\n".join(x for x in (
            j.get("description"),
            "Basic qualifications:\n" + j["basic_qualifications"] if j.get("basic_qualifications") else None,
            "Preferred qualifications:\n" + j["preferred_qualifications"] if j.get("preferred_qualifications") else None,
        ) if x)
        return JobIn(
            source=self.name, source_job_id=str(j.get("id_icims") or j.get("id")), source_url=url,
            company=j.get("company_name") or self.company, title=(j.get("title") or "").strip(),
            description=html_to_text(desc) or j.get("title", ""), location=j.get("normalized_location") or j.get("location"),
            requisition_id=str(j.get("id_icims")) if j.get("id_icims") else None, official_apply_url=url,
            posted_at=None,  # amazon gives a calendar date without time; first-seen time is used instead
        )


class OracleHcmSource(Source):
    """Oracle Recruiting Cloud candidate-experience search (used by JPMorgan Chase and Oracle).

    options: host (e.g. jpmc.fa.oraclecloud.com), site (e.g. CX_1001), keywords.
    """

    def fetch(self, http: Http) -> list[JobIn]:
        host, site = self.options["host"], self.options["site"]
        out: list[JobIn] = []
        for kw in self.options.get("keywords", ["machine learning", "ai engineer"]):
            finder = (f"findReqs;siteNumber={site},keyword=\"{kw}\",sortBy=POSTING_DATES_DESC,"
                      "limit=25")  # non-US results are removed by the location filter
            url = (f"https://{host}/hcmRestApi/resources/latest/recruitingCEJobRequisitions"
                   f"?onlyData=true&expand=requisitionList.secondaryLocations&finder={quote(finder, safe='=;,')}")
            data = http.get_json(url, check_robots=True)
            for item in data.get("items", []):
                out.extend(self.parse(r) for r in item.get("requisitionList", []))
        return out

    def parse(self, r: dict) -> JobIn:
        host, site = self.options["host"], self.options["site"]
        rid = str(r.get("Id"))
        url = f"https://{host}/hcmUI/CandidateExperience/en/sites/{site}/job/{rid}"
        return JobIn(
            source=self.name, source_job_id=rid, source_url=url, company=self.company,
            title=(r.get("Title") or "").strip(), description=html_to_text(r.get("ShortDescriptionStr")) or r.get("Title", ""),
            location=r.get("PrimaryLocation"), work_arrangement=_arrangement(r.get("WorkplaceType")),
            requisition_id=rid, official_apply_url=url, posted_at=parse_dt(r.get("PostedDate")) if "T" in str(r.get("PostedDate", "")) else None,
        )
