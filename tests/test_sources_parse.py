"""Parsers run against small real API samples saved 2026-12-16."""
import json
from pathlib import Path

from jobpilot.sources.ats import AshbySource, GreenhouseSource, LeverSource, html_to_text, parse_dt
from jobpilot.sources.base import build_sources
from jobpilot.config import ROOT

FIX = Path(__file__).parent / "fixtures"


def load(name):
    return json.loads((FIX / name).read_text())


def test_greenhouse_parse():
    src = GreenhouseSource(name="greenhouse:cresta", company="Cresta", kind="greenhouse", token="cresta")
    jobs = [src.parse(j) for j in load("greenhouse_cresta.json")["jobs"]]
    j = jobs[0]
    assert j.source_job_id and j.official_apply_url.startswith("https://")
    assert j.posted_at is not None and j.posted_at.tzinfo is not None
    assert "<" not in j.description and "&lt;" not in j.description
    assert j.requisition_id


def test_lever_parse():
    src = LeverSource(name="lever:palantir", company="Palantir", kind="lever", token="palantir")
    j = src.parse(load("lever_palantir.json")[0])
    assert j.posted_at is not None and j.official_apply_url.endswith("/apply")
    assert len(j.description) > 200


def test_ashby_parse():
    src = AshbySource(name="ashby:distyl", company="Distyl", kind="ashby", token="distyl")
    jobs = [src.parse(j) for j in load("ashby_distyl.json")["jobs"]]
    assert all(j.official_apply_url for j in jobs)
    assert any(j.work_arrangement for j in jobs)


def test_html_to_text_double_escaped():
    assert html_to_text("&lt;p&gt;Hello &amp;amp; bye&lt;/p&gt;") == "Hello & bye"


def test_parse_dt_rejects_naive_and_handles_epoch_ms():
    assert parse_dt("2026-12-15T10:00:00") is None
    assert parse_dt(1786469891368).year == 2026
    assert parse_dt(None) is None


def test_registry_loads_50_startups():
    sources = build_sources(ROOT / "config" / "sources.toml")
    startups = [s for s in sources if s.tier == "startup"]
    assert len(startups) == 50
    assert len({s.name for s in sources}) == len(sources)
