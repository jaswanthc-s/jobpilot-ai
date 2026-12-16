"""What a tailored resume is made of.

Claude writes a ``ResumeSpec`` (summary, bullets that cite profile fact ids, skill groups).
Everything else on the page (name, contact, employers, titles, dates, project, education)
comes from the master profile, so it cannot drift between applications.
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field
from datetime import date
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

from .models import MasterProfile


class _Strict(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)


class SpecBullet(_Strict):
    text: str = Field(min_length=10, max_length=400)
    sources: list[str] = Field(min_length=1, description="profile fact ids, e.g. emp0.f2")


class SpecRole(_Strict):
    ref: str = Field(pattern=r"^emp\d+$")
    bullets: list[SpecBullet] = Field(min_length=1)


class SpecSkillGroup(_Strict):
    name: str = Field(min_length=2, max_length=40)
    items: list[str] = Field(min_length=1)


class ResumeSpec(_Strict):
    job_id: str | None = None
    target_title: str = Field(min_length=2, max_length=80)
    years_claim: Literal[3, 4, 5] = 5
    summary: str = Field(min_length=100, max_length=1200)
    experience: list[SpecRole]
    skills: list[SpecSkillGroup]
    file_stem: str | None = Field(default=None, pattern=r"^[A-Za-z0-9_]{3,60}$")


class JobAnalysis(_Strict):
    """Output of the job-analyst subagent, validated before it is stored."""
    role_reality: str = Field(min_length=3, max_length=300)
    business_problem: str = Field(min_length=3, max_length=600)
    p1: list[str] = Field(min_length=1, max_length=15)
    p2: list[str] = Field(default_factory=list, max_length=15)
    p3: list[str] = Field(default_factory=list, max_length=15)
    exact_tools: list[str] = Field(default_factory=list, max_length=40)
    required_years: float | None = Field(default=None, ge=0, le=40)
    seniority: str | None = None
    domain: str | None = None
    work_arrangement: str | None = None
    salary: str | None = None
    blockers: list[str] = Field(default_factory=list)
    eligibility_flags: list[str] = Field(default_factory=list)
    jd_quality_notes: list[str] = Field(default_factory=list)
    missing_core_skills: list[str] = Field(default_factory=list)
    years_claim: Literal[3, 4, 5] = 5
    fit: Literal["build", "build_with_flags", "stop"]
    fit_reason: str = Field(min_length=3, max_length=600)


# ---------------------------------------------------------------- the page as plain data

@dataclass
class RoleBlock:
    ref: str
    employer: str
    title: str
    dates: str
    end: date | None
    bullets: list[str]


@dataclass
class ProjectBlock:
    name: str
    subtitle: str | None
    tech: str
    bullets: list[str]


@dataclass
class EduBlock:
    institution: str
    gpa: str | None
    line2: str


@dataclass
class ResumeDoc:
    name: str
    contact: str
    summary: str
    roles: list[RoleBlock]
    projects: list[ProjectBlock]
    education: list[EduBlock]
    skills: list[tuple[str, str]]
    title_meta: str = "Resume"
    notes: list[str] = field(default_factory=list)


SEP = "  |  "


def _mmyyyy(d: date | None) -> str:
    return "present" if d is None else f"{d.month:02d}/{d.year}"


def _role_blocks(profile: MasterProfile) -> dict[str, RoleBlock]:
    out = {}
    for i, e in enumerate(profile.employment):
        out[f"emp{i}"] = RoleBlock(f"emp{i}", e.employer, e.title, f"{_mmyyyy(e.start)} – {_mmyyyy(e.end)}",
                                   e.end, list(e.facts))
    return out


def _fixed_parts(profile: MasterProfile) -> tuple[str, str, list[ProjectBlock], list[EduBlock]]:
    name = profile.legal_name or ""
    contact = SEP.join(x for x in (profile.resume_email or profile.email, profile.phone, profile.address) if x)
    projects = []
    for p in profile.projects:
        title, _, sub = p.name.partition(" – ")
        projects.append(ProjectBlock(title.strip(), sub.strip() or None, ", ".join(p.technologies), list(p.facts)))
    edu = []
    for e in profile.education:
        degree = " ".join(x for x in (e.degree, e.field) if x)
        line2 = degree + (SEP + ", ".join(e.coursework) if e.coursework else "")
        edu.append(EduBlock(e.institution, e.gpa, line2))
    return name, contact, projects, edu


def base_doc(profile: MasterProfile) -> ResumeDoc:
    """The base resume exactly as stored in the profile (used to check the template)."""
    name, contact, projects, edu = _fixed_parts(profile)
    skills = [(g.name, ", ".join(g.items)) for g in profile.skill_groups]
    return ResumeDoc(name, contact, profile.summary or "", list(_role_blocks(profile).values()),
                     projects, edu, skills, title_meta=f"{name} – Resume")


def tailored_doc(profile: MasterProfile, spec: ResumeSpec) -> ResumeDoc:
    name, contact, projects, edu = _fixed_parts(profile)
    roles = _role_blocks(profile)
    out_roles = []
    for r in spec.experience:
        if r.ref not in roles:
            raise KeyError(f"unknown role {r.ref}")
        b = roles[r.ref]
        out_roles.append(RoleBlock(b.ref, b.employer, b.title, b.dates, b.end, [x.text for x in r.bullets]))
    skills = [(g.name, ", ".join(g.items)) for g in spec.skills]
    return ResumeDoc(name, contact, spec.summary, out_roles, projects, edu, skills,
                     title_meta=f"{name} – Resume")


def file_stem(profile: MasterProfile, company: str | None, fallback: str | None = None) -> str:
    """Jaswanth_CompanyName (first given name + company without spaces or punctuation)."""
    first = (profile.preferred_name or profile.legal_name or "Resume").split()[0]
    target = company or fallback or "Resume"
    clean = re.sub(r"[^A-Za-z0-9]+", "", target.title() if target.islower() else target)
    return f"{re.sub(r'[^A-Za-z0-9]+', '', first)}_{clean or 'Resume'}"[:60]
