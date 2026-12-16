from __future__ import annotations

import tomllib
from dataclasses import dataclass, field
from pathlib import Path

from ..http import Http
from ..models import JobIn


@dataclass
class Source:
    name: str            # unique, e.g. "greenhouse:anthropic"
    company: str
    kind: str
    token: str
    enabled: bool = True
    tier: str = "startup"
    notes: str = ""
    options: dict = field(default_factory=dict)

    def fetch(self, http: Http) -> list[JobIn]:  # pragma: no cover - overridden
        raise NotImplementedError


def build_sources(path: str | Path) -> list[Source]:
    from .ats import AshbySource, GreenhouseSource, LeverSource, SmartRecruitersSource
    from .corporate import AmazonSource, OracleHcmSource
    kinds = {"greenhouse": GreenhouseSource, "lever": LeverSource, "ashby": AshbySource,
             "smartrecruiters": SmartRecruitersSource, "amazon": AmazonSource, "oracle_hcm": OracleHcmSource}
    with open(path, "rb") as f:
        raw = tomllib.load(f)
    out: list[Source] = []
    for entry in raw.get("source", []):
        kind = entry["kind"]
        if kind not in kinds:
            continue  # manual / alert-only sources have no fetcher
        out.append(kinds[kind](
            name=f"{kind}:{entry['token']}", company=entry["company"], kind=kind, token=entry["token"],
            enabled=entry.get("enabled", True), tier=entry.get("tier", "startup"), notes=entry.get("notes", ""),
            options={k: v for k, v in entry.items() if k not in {"kind", "token", "company", "enabled", "tier", "notes"}},
        ))
    names = [s.name for s in out]
    if len(names) != len(set(names)):
        raise ValueError("duplicate source names in registry")
    return out
