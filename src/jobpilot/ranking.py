"""Tiered ranking. Hard filters run first; this only orders qualified jobs.

Sort order (each tier breaks ties in the one before):
  1. eligibility: OPT explicitly accepted < unknown < no-sponsorship flag
  2. freshness bucket: 1h, 3h, 6h, 12h, 24h, 3d, 7d, unknown, older
  3. location: DFW < Texas < remote US < other US < unknown
  4. skills match: share of your verified skills named in the posting (high first)
  5. applicant count: known low < known high < unknown (unknown is never 0)
  6. direct employer application before job-board-only
"""
from __future__ import annotations

import re
from dataclasses import dataclass
from datetime import datetime

from .util import now

BUCKETS = [(1, "≤1h"), (3, "≤3h"), (6, "≤6h"), (12, "≤12h"), (24, "≤24h"), (72, "≤3d"), (168, "≤7d")]
UNKNOWN_BUCKET, OLD_BUCKET = len(BUCKETS), len(BUCKETS) + 1


def freshness_bucket(posted_at: datetime | None, at: datetime | None = None) -> tuple[int, str]:
    if posted_at is None:
        return UNKNOWN_BUCKET, "posting time unknown"
    hours = ((at or now()) - posted_at).total_seconds() / 3600
    for i, (limit, label) in enumerate(BUCKETS):
        if hours <= limit:
            return i, f"posted {label} ago"
    return OLD_BUCKET, "posted over 7 days ago"


def skills_match(description: str, skills: list[str]) -> float | None:
    if not skills:
        return None
    text = (description or "").lower()
    hits = sum(1 for s in skills if re.search(r"(?<![a-z0-9])" + re.escape(s.lower()) + r"(?![a-z0-9])", text))
    return hits / len(skills)


@dataclass
class Rank:
    key: str
    explanation: str


def rank(*, opt_status: str, no_sponsorship: bool, posted_at: datetime | None, location_tier: int,
         location_label: str, description: str, skills: list[str], applicant_count: int | None,
         direct: bool, at: datetime | None = None) -> Rank:
    elig = 0 if opt_status == "accepted" else (2 if no_sponsorship else 1)
    fb, flabel = freshness_bucket(posted_at, at)
    sm = skills_match(description, skills)
    skill_tier = 3 if sm is None else (0 if sm >= 0.25 else 1 if sm >= 0.12 else 2)
    applicants = 99999 if applicant_count is None else min(applicant_count, 99998)
    key = f"{elig}{fb}{min(location_tier, 9)}{skill_tier}{applicants:05d}{0 if direct else 1}"
    parts = [
        {0: "OPT accepted", 1: "OPT status unknown", 2: "no future sponsorship"}[elig],
        flabel, location_label,
        "skills match unknown" if sm is None else f"skills match {sm:.0%}",
        "applicants unknown" if applicant_count is None else f"{applicant_count} applicants",
        "direct employer" if direct else "job board",
    ]
    return Rank(key, "; ".join(parts))
