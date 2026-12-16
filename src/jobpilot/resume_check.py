"""Deterministic truth and format checks for a tailored resume.

Errors block the resume. Warnings go to the reviewer and into the report.
The reviewer subagent still reads every bullet against its cited facts; these checks catch
the mechanical problems (new numbers, new tools, tools placed before they existed, missing
sections, broken layout) so the model's judgement is never the only safeguard.
"""
from __future__ import annotations

import io
import re
from dataclasses import dataclass, field
from datetime import date

from .models import MasterProfile
from .resume_spec import ResumeDoc, ResumeSpec

BULLETS_PER_ROLE = 8

# Earliest date a tool was released or broadly adopted. A role that ended before this date
# may not mention it. Keys are lower case; matched as whole words.
ERA: dict[str, date] = {
    "chatgpt": date(2022, 11, 30), "gpt-4": date(2023, 3, 14), "gpt-4o": date(2024, 5, 13),
    "claude": date(2023, 3, 14), "anthropic claude": date(2023, 3, 14), "gemini": date(2023, 12, 6),
    "llama": date(2023, 2, 24), "llama 2": date(2023, 7, 18), "llama 3": date(2024, 4, 18),
    "mistral": date(2023, 9, 27), "langchain": date(2022, 10, 25), "llamaindex": date(2022, 11, 9),
    "langsmith": date(2023, 7, 18), "langgraph": date(2024, 1, 22), "crewai": date(2023, 11, 14),
    "autogen": date(2023, 9, 25), "semantic kernel": date(2023, 3, 17), "dspy": date(2023, 1, 1),
    "bedrock": date(2023, 9, 28), "amazon bedrock": date(2023, 9, 28), "azure openai": date(2023, 1, 16),
    "azure ai studio": date(2023, 11, 15), "azure ai foundry": date(2024, 11, 19), "ai foundry": date(2024, 11, 19),
    "vertex ai": date(2021, 5, 18), "mcp": date(2024, 11, 25), "model context protocol": date(2024, 11, 25),
    "pydanticai": date(2024, 12, 1), "pydantic ai": date(2024, 12, 1), "claude code": date(2025, 2, 24),
    "openai agents sdk": date(2025, 3, 11), "a2a": date(2025, 4, 9), "agentcore": date(2025, 7, 16),
    "strands agents": date(2025, 5, 16), "cursor": date(2023, 3, 14), "github copilot": date(2022, 6, 21),
    "vllm": date(2023, 6, 20), "ollama": date(2023, 7, 1), "ragas": date(2023, 8, 1), "qlora": date(2023, 5, 23),
    "chroma": date(2023, 4, 1), "chromadb": date(2023, 4, 1), "pgvector": date(2021, 4, 20),
    "guardrails ai": date(2023, 2, 1), "nemo guardrails": date(2023, 4, 25), "snowflake cortex": date(2023, 11, 1),
    "function calling": date(2023, 6, 13), "tool calling": date(2023, 6, 13), ".net 8": date(2023, 11, 14),
    "openai assistants": date(2023, 11, 6), "gpt": date(2020, 6, 11),
}

# Common technology names. If one appears in a bullet it must be backed by the cited facts,
# the same role's facts, or a skill you confirmed as claimable.
TECH = {
    "python", "java", "scala", "golang", "rust", "c++", "c#", ".net", "typescript", "javascript", "sql",
    "r", "kotlin", "swift", "spark", "pyspark", "kafka", "airflow", "dbt", "flink", "hadoop",
    "databricks", "snowflake", "redshift", "bigquery", "postgresql", "mysql", "mongodb", "redis",
    "dynamodb", "cassandra", "elasticsearch", "opensearch", "pinecone", "faiss", "weaviate", "milvus", "qdrant",
    "aws", "azure", "gcp", "google cloud", "lambda", "s3", "ec2", "ecs", "eks", "sagemaker", "aws glue",
    "kubernetes", "docker", "terraform", "helm", "jenkins", "gitlab", "github actions", "argo cd", "kubeflow",
    "mlflow", "triton", "onnx", "tensorrt", "cuda", "pytorch", "tensorflow", "keras", "jax",
    "scikit-learn", "xgboost", "lightgbm", "catboost", "hugging face", "transformers", "bert", "spacy", "nltk",
    "lora", "peft", "rlhf", "dpo", "fastapi", "flask", "django", "react", "next.js", "node.js", "graphql",
    "grpc", "openai", "anthropic", "opentelemetry", "prometheus", "grafana", "datadog", "splunk", "tableau",
    "power bi", "looker", "hl7", "fhir", "edi", "openshift", "salesforce", "servicenow", "sap", "unity catalog",
    "delta lake", "iceberg", "streamlit", "gradio", "pandas", "numpy", "polars", "celery", "rabbitmq",
    "azure ai search", "cognitive search", "kendra", "textract", "amazon comprehend", "document ai",
}

BANNED = [
    "leverag", "cutting-edge", "cutting edge", "spearhead", "transformative", "robust", "synerg", "seamless",
    "state-of-the-art", "best-in-class", "world-class", "game-chang", "revolutioniz", "utiliz", "passionate",
    "innovative solution", "delve", "harness", "empower", "orchestrated the", "paradigm", "visionary",
]
SENIOR_WORDS = re.compile(r"\b(lead|principal|staff|manager|director|head of|vp)\b", re.I)
NUM = re.compile(r"(?<![A-Za-z0-9.\-])(\d+(?:\.\d+)?)")
YEARS = re.compile(r"\b(\d+)\+?\s*years?\b", re.I)


@dataclass
class Issue:
    level: str  # "error" | "warning"
    code: str
    where: str
    detail: str

    def as_dict(self) -> dict:
        return self.__dict__.copy()


@dataclass
class ContentReport:
    issues: list[Issue] = field(default_factory=list)
    metric_bullets: int = 0
    xyz_bullets: int = 0
    added_skills: list[str] = field(default_factory=list)
    experience_months: int = 0

    @property
    def errors(self) -> list[Issue]:
        return [i for i in self.issues if i.level == "error"]

    def add(self, level: str, code: str, where: str, detail: str) -> None:
        self.issues.append(Issue(level, code, where, detail))


def _norm(s: str) -> str:
    return re.sub(r"\s+", " ", s.lower().replace("–", "-").replace("—", "-")).strip()


def _has_term(text: str, term: str) -> bool:
    return re.search(r"(?<![\w.#+])" + re.escape(term) + r"(?![\w#+])", text) is not None


def _numbers(text: str) -> set[str]:
    return {n.rstrip("0").rstrip(".") if "." in n else n for n in NUM.findall(text)}


def atomize(skill: str) -> list[str]:
    """'AWS (Lambda, S3, EC2)' -> ['aws', 'lambda', 's3', 'ec2'] (also keeps the whole item)."""
    m = re.match(r"^(.+?)\s*\((.+)\)$", skill.strip())
    if not m:
        return [_norm(skill)]
    return [_norm(skill), _norm(m.group(1))] + [_norm(x) for x in m.group(2).split(",") if x.strip()]


def experience_months(profile: MasterProfile, today: date | None = None) -> int:
    today = today or date.today()
    total = 0
    for e in profile.employment:
        end = e.end or today
        total += max(0, (end.year - e.start.year) * 12 + end.month - e.start.month + 1)
    return total


def lexicon(profile: MasterProfile) -> set[str]:
    terms = set(TECH) | set(ERA)
    for s in profile.skills:
        terms.update(atomize(s))
    for c in profile.claimable_skills:
        terms.update(atomize(c.name))
    return {t for t in terms if len(t) > 1}


def check_content(profile: MasterProfile, spec: ResumeSpec, today: date | None = None) -> ContentReport:
    rep = ContentReport()
    facts = profile.fact_index()
    lex = lexicon(profile)
    claimable = {}
    for c in profile.claimable_skills:
        for t in atomize(c.name):
            claimable[t] = c
    profile_skills = {t for s in profile.skills for t in atomize(s)}
    profile_skills |= {t for pr in profile.projects for s in pr.technologies for t in atomize(s)}

    # ---- structure: every role, in profile order, never invented
    want = [f"emp{i}" for i in range(len(profile.employment))]
    got = [r.ref for r in spec.experience]
    if got != want:
        rep.add("error", "roles", "experience", f"roles must be {want} in that order, got {got}")

    for role in spec.experience:
        if role.ref not in want:
            continue
        idx = int(role.ref[3:])
        emp = profile.employment[idx]
        where_role = f"{emp.employer}"
        role_facts = " ".join(_norm(f) for k, f in facts.items() if k.startswith(role.ref + "."))
        if len(role.bullets) != BULLETS_PER_ROLE:
            rep.add("error", "bullet_count", where_role, f"{len(role.bullets)} bullets, need {BULLETS_PER_ROLE}")
        for n, b in enumerate(role.bullets, 1):
            where = f"{where_role} bullet {n}"
            text = _norm(b.text)
            bad = [s for s in b.sources if s not in facts]
            foreign = [s for s in b.sources if s in facts and not s.startswith(role.ref + ".")]
            if bad:
                rep.add("error", "unknown_fact", where, f"cites unknown fact ids {bad}")
            if foreign:
                rep.add("error", "foreign_fact", where, f"cites facts from another role {foreign}")
            cited = " ".join(_norm(facts[s]) for s in b.sources if s in facts)
            # numbers must come from the cited facts (the metrics bank lives in the facts)
            extra = _numbers(text) - _numbers(cited)
            if extra:
                rep.add("error", "new_number", where, f"numbers not in the cited facts: {sorted(extra)}")
            if "%" in text or re.search(r"from \d+.*? to \d+", text):
                rep.metric_bullets += 1
            if "measured by" in text or "as measured" in text:
                rep.xyz_bullets += 1
            if "$" in b.text or re.search(r"\bteam of\b|\bmillion\b|\bbillion\b|\brevenue\b", text):
                if not ("$" in cited or "million" in cited or "team of" in cited or "revenue" in cited):
                    rep.add("error", "money_or_team", where, "dollar, revenue or team-size claim not in facts")
            for term in sorted(lex, key=len, reverse=True):
                if not _has_term(text, term):
                    continue
                era = ERA.get(term)
                if era and emp.end and era > emp.end:
                    rep.add("error", "era", where,
                            f"'{term}' (from {era:%m/%Y}) is placed in a role that ended {emp.end:%m/%Y}")
                    continue
                if _has_term(cited, term) or _has_term(role_facts, term):
                    continue
                c = claimable.get(term)
                if c is not None:
                    if c.not_before and emp.end and c.not_before > emp.end:
                        rep.add("error", "claimable_era", where, f"'{term}' confirmed only from {c.not_before}")
                    elif term not in rep.added_skills:
                        rep.added_skills.append(term)
                    continue
                rep.add("error", "unsupported_term", where,
                        f"'{term}' is not in this role's facts or your confirmed claimable skills")
            for phrase in BANNED:
                if phrase in text:
                    rep.add("error", "ai_phrase", where, f"avoid '{phrase}…'")
            if re.search(r"https?://|www\.|@", b.text):
                rep.add("error", "link", where, "no links or addresses in bullets")
            if len(b.text) > 260:
                rep.add("warning", "long_bullet", where, "longer than two lines is likely")

    # ---- summary
    s = _norm(spec.summary)
    rep.experience_months = experience_months(profile, today)
    claims = [int(x) for x in YEARS.findall(spec.summary)]
    if spec.years_claim not in claims:
        rep.add("error", "years", "summary", f"summary must state '{spec.years_claim}+ years'")
    if any(c != spec.years_claim for c in claims):
        rep.add("error", "years", "summary", f"summary mentions other year counts {claims}")
    if spec.years_claim * 12 > rep.experience_months:
        rep.add("warning", "years_support", "summary",
                f"'{spec.years_claim}+ years' exceeds dated experience "
                f"({rep.experience_months // 12} y {rep.experience_months % 12} m); flag in report")
    all_facts = " ".join(_norm(f) for f in facts.values())
    other_nums = _numbers(re.sub(YEARS, "", s)) - _numbers(all_facts)
    if other_nums:
        rep.add("error", "new_number", "summary", f"numbers not in any fact: {sorted(other_nums)}")
    support = all_facts + " " + _norm(profile.summary or "") + " " + " ".join(profile_skills)
    for term in sorted(lex, key=len, reverse=True):
        if _has_term(s, term) and not _has_term(support, term) and term not in claimable:
            rep.add("error", "unsupported_term", "summary", f"'{term}' is not in your profile")
        elif _has_term(s, term) and term in claimable and term not in rep.added_skills:
            rep.added_skills.append(term)
    if SENIOR_WORDS.search(spec.summary):
        rep.add("warning", "seniority", "summary", "uses lead/principal/staff/manager wording")
    for phrase in BANNED:
        if phrase in s:
            rep.add("error", "ai_phrase", "summary", f"avoid '{phrase}…'")
    sentences = [x for x in re.split(r"(?<=[.!?])\s+", spec.summary.strip()) if x]
    if not 4 <= len(sentences) <= 5:
        rep.add("warning", "summary_length", "summary", f"{len(sentences)} sentences (aim for 4–5)")

    # ---- skills
    if not 4 <= len(spec.skills) <= 5:
        rep.add("error", "skill_groups", "skills", f"{len(spec.skills)} categories (need 4–5)")
    seen: dict[str, str] = {}
    for g in spec.skills:
        for item in g.items:
            parts = atomize(item)
            key = parts[0]
            if key in seen:
                rep.add("error", "duplicate_skill", "skills", f"'{item}' is in '{seen[key]}' and '{g.name}'")
            seen[key] = g.name
            pieces = parts[1:] if len(parts) > 1 else parts
            for piece in pieces:
                if piece in profile_skills or _has_term(all_facts, piece):
                    continue
                if piece in claimable:
                    if piece not in rep.added_skills:
                        rep.added_skills.append(piece)
                    continue
                rep.add("error", "unsupported_skill", "skills",
                        f"'{item}' is not in your profile or confirmed claimable skills")
            if re.search(r"certif", item, re.I) and not any(_norm(item) == _norm(c) for c in profile.certifications):
                rep.add("error", "certification", "skills", f"'{item}' is not a certification you hold")

    # ---- prompt guidance, not blocking
    if not 3 <= rep.metric_bullets <= 5:
        rep.add("warning", "metric_bullets", "experience", f"{rep.metric_bullets} metric bullets (aim for 3–5)")
    if rep.xyz_bullets < 3:
        rep.add("warning", "xyz", "experience", f"{rep.xyz_bullets} 'measured by' bullets (aim for 3+)")
    return rep


def verify_pdf(pdf: bytes, doc: ResumeDoc) -> list[str]:
    """Reopen the rendered PDF and confirm it is one page and every line of text is present."""
    from pypdf import PdfReader

    problems = []
    reader = PdfReader(io.BytesIO(pdf))
    if len(reader.pages) != 1:
        problems.append(f"PDF has {len(reader.pages)} pages")
    text = re.sub(r"\s+", " ", " ".join(p.extract_text() or "" for p in reader.pages))
    flat = text.replace(" ", "")
    expected = [doc.name, doc.summary] + [b for r in doc.roles for b in r.bullets] + \
               [r.employer for r in doc.roles] + [r.dates for r in doc.roles] + \
               [b for p in doc.projects for b in p.bullets] + [items for _, items in doc.skills]
    for e in expected:
        if e.replace(" ", "") not in flat:
            problems.append(f"text missing from PDF: {e[:60]}…")
    return problems
