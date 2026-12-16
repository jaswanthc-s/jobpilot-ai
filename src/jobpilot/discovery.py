"""One discovery run: fetch every enabled source, dedup, filter, rank. No AI.

Safe to run every 2 hours from Windows Task Scheduler. A run lock prevents
overlap; each source succeeds or fails on its own; a restricted source is
recorded and skipped, never retried within the run.
"""
from __future__ import annotations

import json
import os
import socket
from dataclasses import dataclass, field
from datetime import timedelta
from pathlib import Path

from . import store
from .config import Settings
from .dedup import find_duplicate
from .filters import evaluate, role_check, location_tier
from .http import Http, SourceFailed, SourceRestricted
from .models import JobIn, MasterProfile
from .ranking import rank
from .sources.base import Source
from .states import Status
from .util import now

LOCK = "discovery"
DIRECT_SOURCES = ("greenhouse", "lever", "ashby", "smartrecruiters", "amazon", "oracle_hcm", "workday", "sitemap", "apple")


@dataclass
class RunReport:
    ok: bool = True
    skipped_reason: str | None = None
    sources: dict[str, dict] = field(default_factory=dict)
    new_jobs: list[str] = field(default_factory=list)
    qualified: list[str] = field(default_factory=list)


def load_skills(settings: Settings) -> list[str]:
    path = settings.data_dir / "profile" / "master_profile.json"
    if not path.exists():
        return []
    return MasterProfile.model_validate_json(path.read_text("utf-8")).skills


def prefilter(job: JobIn, settings: Settings) -> str | None:
    """Cheap checks before anything is stored, so the database holds only plausible jobs."""
    ok, why = role_check(job.title, job.description, settings.search.excluded_title_terms)
    if not ok:
        return why
    tier, _ = location_tier(job.location, job.work_arrangement)
    if tier == 9:
        return "outside US"
    if job.posted_at and now() - job.posted_at > timedelta(days=settings.search.max_posting_age_days):
        return "older than max_posting_age_days"
    return None


def ingest(conn, job: JobIn, settings: Settings, skills: list[str]) -> tuple[str, bool, bool]:
    """Store one job (or attach it to its duplicate). Returns (job_id, is_new, qualified)."""
    existing, _ = find_duplicate(conn, job)
    if existing:
        store.add_source(conn, existing, job.source, job.source_job_id, job.source_url)
        return existing, False, store.get_job(conn, existing)["status"] != Status.FILTERED_OUT.value
    job_id = store.insert_job(conn, job)
    r = evaluate(job.title, job.description, job.location, job.work_arrangement,
                 max_required_years=settings.search.max_required_years,
                 excluded_terms=settings.search.excluded_title_terms, known_required_years=job.required_years_min)
    rk = rank(opt_status=r.opt_status, no_sponsorship=any("sponsorship" in f for f in r.flags),
              posted_at=job.posted_at, location_tier=r.location_tier, location_label=r.location_label,
              description=job.description, skills=skills, applicant_count=job.applicant_count,
              direct=job.source.split(":")[0] in DIRECT_SOURCES) if r.qualified else None
    # Unknown posting time is never treated as recent; the first-seen time is shown beside it.
    explanation = rk.explanation if rk else None
    if rk and job.posted_at is None:
        explanation += f"; first seen {now():%Y-%m-%d %H:%M} UTC"
    store.record_evaluation(conn, job_id, opt_status=r.opt_status, everify_status=r.everify_status,
                            required_years=r.required_years, preferred_years=r.preferred_years,
                            rank_key=rk.key if rk else None, rank_explanation=explanation,
                            evidence=r.evidence, source_url=job.source_url)
    if r.qualified:
        store.transition(conn, job_id, Status.QUALIFIED, evidence="; ".join(r.flags) or None)
    else:
        store.transition(conn, job_id, Status.FILTERED_OUT, evidence="; ".join(r.reasons))
    return job_id, True, r.qualified


def run(conn, settings: Settings, sources: list[Source], http: Http | None = None) -> RunReport:
    report = RunReport()
    if settings.run.paused:
        report.ok, report.skipped_reason = False, "paused"
        return report
    owner = f"{socket.gethostname()}:{os.getpid()}"
    if not store.acquire_lock(conn, LOCK, owner, ttl=timedelta(minutes=90)):
        report.ok, report.skipped_reason = False, "another discovery run is in progress"
        return report
    http = http or Http()
    skills = load_skills(settings)
    try:
        for src in sources:
            if not src.enabled:
                continue
            run_id = store.start_source_run(conn, src.name)
            stats = {"found": 0, "stored_new": 0, "qualified_new": 0, "prefiltered": 0}
            try:
                jobs = src.fetch(http)
            except SourceRestricted as e:
                store.finish_source_run(conn, run_id, "restricted", error=str(e))
                report.sources[src.name] = {"outcome": "restricted", "error": str(e)}
                continue
            except (SourceFailed, ValueError, KeyError) as e:
                store.finish_source_run(conn, run_id, "failed", error=f"{type(e).__name__}: {e}")
                report.sources[src.name] = {"outcome": "failed", "error": str(e)}
                continue
            stats["found"] = len(jobs)
            for job in jobs:
                if prefilter(job, settings):
                    stats["prefiltered"] += 1
                    continue
                job_id, is_new, qualified = ingest(conn, job, settings, skills)
                if is_new:
                    stats["stored_new"] += 1
                    report.new_jobs.append(job_id)
                    if qualified:
                        stats["qualified_new"] += 1
                        report.qualified.append(job_id)
            store.finish_source_run(conn, run_id, "ok", found=stats["found"], new_jobs=stats["stored_new"])
            report.sources[src.name] = {"outcome": "ok", **stats}
    finally:
        store.release_lock(conn, LOCK, owner)
    return report
