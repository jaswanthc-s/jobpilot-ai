"""Validated data shapes. Unknown values stay None; nothing is defaulted to a guess."""
from __future__ import annotations

from datetime import date, datetime
from enum import StrEnum
from typing import ClassVar, Literal

from pydantic import BaseModel, ConfigDict, Field, HttpUrl, field_validator, model_validator


class _Strict(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)


# ---------------------------------------------------------------- jobs

class JobIn(_Strict):
    """A job as captured from a source, before dedup."""
    source: str
    source_job_id: str | None = None
    source_url: str | None = None
    company: str = Field(min_length=1)
    title: str = Field(min_length=1)
    description: str = Field(min_length=1)
    location: str | None = None
    work_arrangement: Literal["remote", "hybrid", "onsite"] | None = None
    employment_type: str | None = None
    salary_min: int | None = None
    salary_max: int | None = None
    salary_currency: str | None = None
    requisition_id: str | None = None
    required_years_min: float | None = Field(default=None, ge=0, le=40)
    preferred_years_min: float | None = Field(default=None, ge=0, le=40)
    official_apply_url: str | None = None
    posted_at: datetime | None = None          # None = unknown, never "now"
    applicant_count: int | None = Field(default=None, ge=0)  # None = unknown, never 0
    applicant_count_meaning: str | None = None
    work_auth_restrictions: str | None = None

    @field_validator("posted_at")
    @classmethod
    def _tz_aware(cls, v: datetime | None) -> datetime | None:
        if v is not None and v.tzinfo is None:
            raise ValueError("posted_at must include a time zone")
        return v


# ---------------------------------------------------------------- master profile

class WorkAuthStatus(StrEnum):
    UNKNOWN = "unknown"
    US_CITIZEN = "us_citizen"
    PERMANENT_RESIDENT = "permanent_resident"
    F1_OPT = "f1_opt"
    F1_STEM_OPT = "f1_stem_opt"
    H1B = "h1b"
    OTHER = "other"


class WorkAuthorization(_Strict):
    status: WorkAuthStatus = WorkAuthStatus.UNKNOWN
    ead_valid_from: date | None = None
    ead_valid_until: date | None = None
    requires_future_sponsorship: bool | None = None
    verified_by_user_at: datetime | None = None  # set only when you confirm it in the profile UI
    notes: str | None = None

    @model_validator(mode="after")
    def _dates(self):
        if self.ead_valid_from and self.ead_valid_until and self.ead_valid_until < self.ead_valid_from:
            raise ValueError("ead_valid_until is before ead_valid_from")
        return self

    @property
    def verified(self) -> bool:
        return self.status != WorkAuthStatus.UNKNOWN and self.verified_by_user_at is not None


class Education(_Strict):
    institution: str
    degree: str
    field: str | None = None
    start: date | None = None
    end: date | None = None
    gpa: str | None = None
    coursework: list[str] = Field(default_factory=list)


class Employment(_Strict):
    employer: str
    title: str
    location: str | None = None
    start: date
    end: date | None = None   # None = current
    facts: list[str] = Field(default_factory=list,
                             description="Verified statements; resume bullets must cite these by id")

    @model_validator(mode="after")
    def _dates(self):
        if self.end and self.end < self.start:
            raise ValueError(f"{self.employer}: end before start")
        return self


class Project(_Strict):
    name: str
    url: HttpUrl | None = None
    facts: list[str] = Field(default_factory=list)
    technologies: list[str] = Field(default_factory=list)


class SkillGroup(_Strict):
    name: str = Field(min_length=1)
    items: list[str] = Field(min_length=1)


class ClaimableSkill(_Strict):
    """A skill you confirmed you can discuss in an interview, though it is not in a fact.
    Only these (plus profile skills) may be added to a tailored resume."""
    name: str = Field(min_length=1)
    confirmed_at: datetime
    note: str | None = None
    not_before: date | None = None  # earliest date you used it; blocks it at older employers


class MasterProfile(_Strict):
    legal_name: str | None = None
    preferred_name: str | None = None
    email: str | None = Field(default=None, pattern=r"^[^@\s]+@[^@\s]+\.[^@\s]+$")
    resume_email: str | None = Field(default=None, pattern=r"^[^@\s]+@[^@\s]+\.[^@\s]+$",
                                     description="Shown on resumes; falls back to email")
    phone: str | None = None
    address: str | None = None
    linkedin_url: HttpUrl | None = None
    github_url: HttpUrl | None = None
    portfolio_url: HttpUrl | None = None
    education: list[Education] = Field(default_factory=list)
    employment: list[Employment] = Field(default_factory=list)
    projects: list[Project] = Field(default_factory=list)
    summary: str | None = None  # base resume summary (verified wording)
    skills: list[str] = Field(default_factory=list)
    skill_groups: list[SkillGroup] = Field(default_factory=list)  # base resume layout
    claimable_skills: list[ClaimableSkill] = Field(default_factory=list)
    certifications: list[str] = Field(default_factory=list)
    work_authorization: WorkAuthorization = Field(default_factory=WorkAuthorization)
    salary_expectation: str | None = None
    relocation: str | None = None
    travel: str | None = None
    availability: str | None = None

    REQUIRED_FOR_APPLYING: ClassVar[tuple[str, ...]] = ("legal_name", "email", "phone", "address")

    def missing_for_applying(self) -> list[str]:
        missing = [f for f in self.REQUIRED_FOR_APPLYING if not getattr(self, f)]
        if not self.education:
            missing.append("education")
        if not self.employment:
            missing.append("employment")
        if not self.work_authorization.verified:
            missing.append("work_authorization (not verified)")
        return missing

    def fact_index(self) -> dict[str, str]:
        """Stable ids for every verified fact, e.g. emp0.f2, proj1.f0.
        Tailored resume bullets must cite these ids."""
        idx: dict[str, str] = {}
        for i, e in enumerate(self.employment):
            for j, f in enumerate(e.facts):
                idx[f"emp{i}.f{j}"] = f
        for i, p in enumerate(self.projects):
            for j, f in enumerate(p.facts):
                idx[f"proj{i}.f{j}"] = f
        return idx
