from __future__ import annotations

import tomllib
from pathlib import Path

from pydantic import BaseModel, Field, model_validator

ROOT = Path(__file__).resolve().parents[2]


class RunSettings(BaseModel):
    paused: bool = False
    dry_run: bool = True
    submission_enabled: bool = False
    discovery_interval_hours: int = Field(default=2, ge=1, le=24)


class SearchSettings(BaseModel):
    max_required_years: float = 5
    primary_roles: list[str] = []
    related_roles: list[str] = []
    excluded_title_terms: list[str] = []
    max_posting_age_days: int = Field(default=14, ge=1, le=365)


class LocationSettings(BaseModel):
    tier1: list[str] = []
    tier2_state: str = "TX"
    tier3_remote_us: bool = True


class ResumeSettings(BaseModel):
    approve_at: float = 85
    revise_at: float = 70
    max_revisions: int = Field(default=2, ge=0, le=5)

    @model_validator(mode="after")
    def _order(self):
        if self.revise_at > self.approve_at:
            raise ValueError("revise_at must be <= approve_at")
        return self


class BackupSettings(BaseModel):
    drive_folder: str = ""
    keep_snapshots: int = 14


class Settings(BaseModel):
    data_dir: Path = Path("data")
    run: RunSettings = RunSettings()
    search: SearchSettings = SearchSettings()
    locations: LocationSettings = LocationSettings()
    resume: ResumeSettings = ResumeSettings()
    backup: BackupSettings = BackupSettings()

    @property
    def db_path(self) -> Path:
        return self.data_dir / "jobpilot.db"

    @property
    def may_submit(self) -> bool:
        """Global gate. Per-portal approval is checked separately."""
        return self.run.submission_enabled and not self.run.paused and not self.run.dry_run


def load_settings(path: str | Path | None = None) -> Settings:
    path = Path(path) if path else ROOT / "config" / "settings.toml"
    if not path.exists():
        path = ROOT / "config" / "settings.example.toml"
    with open(path, "rb") as f:
        raw = tomllib.load(f)
    s = Settings.model_validate(raw)
    if not s.data_dir.is_absolute():
        s.data_dir = (ROOT / s.data_dir).resolve()
    return s
