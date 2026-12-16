"""Resume template, truth checks, layout checks and the approve/revise flow.
Uses a synthetic profile; no real personal data in the repo."""
import json
from datetime import date

import pytest

from jobpilot import artifacts, resume_pipeline as rp, store
from jobpilot.config import Settings
from jobpilot.models import MasterProfile
from jobpilot.resume_check import check_content, verify_pdf
from jobpilot.resume_render import _orphans, _Wrapped, render
from jobpilot.resume_spec import JobAnalysis, ResumeSpec, base_doc, file_stem, tailored_doc
from jobpilot.states import Status
from conftest import make_job

NEW = [
    "Built retrieval-augmented question answering in Python with LangChain, Anthropic Claude, and hybrid vector search for underwriting document review in a regulated bank.",
    "Reduced average document review time by 38%, measured by handling time per file before and after rollout, by shipping a RAG pipeline with LangChain and embeddings.",
    "Improved answer accuracy from 71% to 89% on a 500-question labeled evaluation set by adding reranking and citation-grounded responses, and made the set a release gate.",
    "Built agents with LangGraph and MCP that call internal REST APIs and Snowflake with schema-validated outputs, role-based access, and audit logging for every tool call.",
    "Lowered LLM cost per request by 27% while keeping p95 latency under 2.5 seconds by routing simple queries to smaller models and caching repeated retrievals.",
    "Shipped prototypes with Claude Code, building FastAPI services and React front ends, then deployed them with Docker, Kubernetes, and GitHub Actions on AWS.",
    "Ran MLOps with MLflow and SageMaker Pipelines for versioning, deployment, and drift monitoring, and added guardrails, PII redaction, and OpenTelemetry tracing.",
    "Met with loan processing and underwriting teams to map their review steps, and turned a requested summarization chatbot into a conditions checklist that matched their work.",
]
OLD = [
    "Built ML models with Scikit-learn, XGBoost, TensorFlow, and PyTorch for healthcare classification, covering feature engineering, cross-validation, and hyperparameter tuning.",
    "Developed NLP pipelines with Hugging Face Transformers (BERT) and spaCy for clinical text classification and entity extraction, evaluated with precision, recall, and F1.",
    "Reduced nightly data pipeline runtime by 31%, measured by average job duration over a month of runs, by repartitioning PySpark jobs and moving joins to Databricks Delta tables.",
    "Built semantic search over clinical documents using sentence embeddings and FAISS, combined with keyword search, and prepared training data from Snowflake and Redshift with SQL.",
    "Worked directly with enterprise client stakeholders, running discovery sessions and turning ambiguous requests into requirements, success criteria, and delivery plans.",
    "Built Dockerized Flask REST API microservices to serve ML models to client applications, with request validation, logging, and health checks for each service.",
    "Deployed and monitored models on AWS SageMaker and Google Cloud Vertex AI, tracking model performance, data drift, and pipeline health, with CI/CD in Jenkins.",
    "Ran demos, user training, and feedback sessions with client teams, and turned recurring requests into reusable components that later projects picked up directly.",
]
PROJ = [
    "Built a document intelligence app that reads pay stubs, bank statements, and tax returns and turns unstructured PDFs into structured borrower summaries.",
    "Implemented a retrieval pipeline that chunks documents, generates embeddings, stores them in a vector database, and retrieves context for grounded answers.",
    "Added conversational Q&A so users can ask natural-language questions across borrower documents and get answers grounded in retrieved source content.",
]
SKILLS = [
    ("Generative AI & Agents", ["Claude", "GPT", "Bedrock", "RAG", "AI Agents", "LangChain", "LangGraph", "MCP"]),
    ("Machine Learning & NLP", ["PyTorch", "TensorFlow", "Scikit-learn", "XGBoost", "Hugging Face Transformers", "BERT", "spaCy"]),
    ("Data & Vector Search", ["SQL", "PySpark", "Databricks", "Snowflake", "Redshift", "Embeddings", "FAISS"]),
    ("MLOps & Cloud", ["MLflow", "SageMaker", "Vertex AI", "AWS (Lambda, S3, EC2)", "Docker", "Kubernetes", "Jenkins"]),
    ("Engineering & Delivery", ["Python", "FastAPI", "Flask", "React", "REST APIs", "OpenTelemetry", "Claude Code"]),
]
SUMMARY = ("AI/ML Engineer with 5+ years of experience building Generative AI, machine learning, and NLP systems in "
           "Python for regulated financial-services and healthcare teams. Builds RAG pipelines and AI agents with "
           "LangChain, LangGraph, and MCP on Anthropic Claude and Amazon Bedrock, with evaluation sets that gate "
           "releases. Trains and tunes models with PyTorch, TensorFlow, and Hugging Face Transformers, and ships them "
           "through FastAPI, Docker, Kubernetes, and MLflow on AWS. Works directly with business users to map "
           "workflows and scope problems before building, then hardens prototypes with guardrails and monitoring.")


def profile_dict() -> dict:
    flat = []
    for _, items in SKILLS:
        for it in items:
            if "(" in it:
                flat += ["AWS", "Lambda", "S3", "EC2"]
            else:
                flat.append(it)
    return {
        "legal_name": "Alex Example Person", "email": "apply@example.com", "resume_email": "alex@example.com",
        "phone": "+1 (555) 010-0000", "address": "Irving, TX",
        "summary": SUMMARY,
        "education": [{"institution": "Example State University", "degree": "M.S.", "field": "Computer Science",
                       "gpa": "4.0", "coursework": ["Data Mining", "Applied ML"]}],
        "employment": [
            {"employer": "Example Bank", "title": "AI/ML Engineer", "start": "2025-01-01", "end": None, "facts": NEW},
            {"employer": "Example Consulting", "title": "System Analyst", "start": "2021-01-01",
             "end": "2023-12-31", "facts": OLD},
        ],
        "projects": [{"name": "DocLens – Mortgage Document Analyzer", "facts": PROJ,
                      "technologies": ["Python", "Next.js", "OpenAI API", "GCP"]}],
        "skills": flat,
        "skill_groups": [{"name": n, "items": i} for n, i in SKILLS],
        "work_authorization": {"status": "f1_stem_opt", "verified_by_user_at": "2026-12-16T00:00:00Z"},
    }


@pytest.fixture
def profile() -> MasterProfile:
    return MasterProfile.model_validate(profile_dict())


def spec_from_facts(p: MasterProfile, **changes) -> ResumeSpec:
    d = {"target_title": "AI/ML Engineer", "years_claim": 5, "summary": SUMMARY,
         "experience": [{"ref": f"emp{i}", "bullets": [{"text": f, "sources": [f"emp{i}.f{j}"]}
                                                      for j, f in enumerate(e.facts)]}
                        for i, e in enumerate(p.employment)],
         "skills": [{"name": n, "items": i} for n, i in SKILLS]}
    d.update(changes)
    return ResumeSpec.model_validate(d)


def codes(rep):
    return {i.code for i in rep.errors}


# ---------------------------------------------------------------- template

def test_base_resume_renders_one_full_page(profile):
    doc = base_doc(profile)
    r = render(doc)
    assert r.ok, r.problems
    assert r.fill >= 0.95 and r.params.size == 9.0
    assert verify_pdf(r.pdf, doc) == []
    assert render(doc).pdf == r.pdf  # byte-identical: checksums are stable


def test_overflow_and_underfill_are_reported_not_squeezed(profile):
    long = spec_from_facts(profile)
    for role in long.experience:
        for b in role.bullets:
            b.text = (b.text + " ") * 3
    r = render(tailored_doc(profile, long))
    assert not r.ok and r.pdf is None and "cut about" in r.problems[0]

    short = spec_from_facts(profile)
    for role in short.experience:
        role.bullets = role.bullets[:2]
    r = render(tailored_doc(profile, short))
    assert not r.ok and any("add about" in p for p in r.problems)


def test_orphan_detection():
    w = _Wrapped(["one line summary"], [[["first line of a bullet", "word"]]], [])
    assert len(_orphans(w)) == 1
    w = _Wrapped(["x"], [[["first line of a bullet", "three words here"]]], [])
    assert _orphans(w) == []


def test_file_stem(profile):
    assert file_stem(profile, "Acme AI, Inc.") == "Alex_AcmeAIInc"
    assert file_stem(profile, None, "AIArchitect Dallas") == "Alex_AIArchitectDallas"


# ---------------------------------------------------------------- truth checks

def test_facts_as_bullets_pass(profile):
    rep = check_content(profile, spec_from_facts(profile), date(2026, 12, 16))
    assert rep.errors == []
    assert rep.metric_bullets == 4


def test_new_number_rejected(profile):
    s = spec_from_facts(profile)
    s.experience[0].bullets[1].text = s.experience[0].bullets[1].text.replace("38%", "45%")
    assert "new_number" in codes(check_content(profile, s))


def test_era_check_blocks_new_tools_at_old_role(profile):
    s = spec_from_facts(profile)
    s.experience[1].bullets[0].text += " Later moved the pipeline to LangGraph."
    rep = check_content(profile, s)
    assert any(i.code == "era" and "langgraph" in i.detail for i in rep.errors)


def test_unsupported_tool_needs_claimable_confirmation(profile):
    s = spec_from_facts(profile)
    s.experience[0].bullets[0].text += " Streamed events through Kafka."
    assert "unsupported_term" in codes(check_content(profile, s))
    d = profile_dict()
    d["claimable_skills"] = [{"name": "Kafka", "confirmed_at": "2026-12-16T00:00:00Z"}]
    p2 = MasterProfile.model_validate(d)
    rep = check_content(p2, s)
    assert rep.errors == [] and rep.added_skills == ["kafka"]


def test_tool_from_another_role_is_not_borrowed(profile):
    s = spec_from_facts(profile)
    s.experience[1].bullets[5].text = s.experience[1].bullets[5].text.replace("Flask", "FastAPI")
    assert "unsupported_term" in codes(check_content(profile, s))


def test_citation_rules(profile):
    s = spec_from_facts(profile)
    s.experience[0].bullets[0].sources = ["emp1.f0"]
    s.experience[1].bullets[0].sources = ["emp1.f99"]
    c = codes(check_content(profile, s))
    assert {"foreign_fact", "unknown_fact"} <= c


def test_structure_rules(profile):
    s = spec_from_facts(profile)
    s.experience[0].bullets.pop()
    s.experience[0].bullets[0].text = "Spearheaded " + s.experience[0].bullets[0].text
    s.experience = list(reversed(s.experience))
    c = codes(check_content(profile, s))
    assert {"bullet_count", "ai_phrase", "roles"} <= c


def test_summary_and_skills_rules(profile):
    s = spec_from_facts(profile, summary=SUMMARY.replace("5+ years", "7+ years"))
    assert "years" in codes(check_content(profile, s))
    groups = [{"name": n, "items": i} for n, i in SKILLS]
    groups[0]["items"] = groups[0]["items"] + ["Kafka", "PyTorch"]
    s = spec_from_facts(profile, skills=groups)
    c = codes(check_content(profile, s))
    assert {"unsupported_skill", "duplicate_skill"} <= c


def test_years_claim_beyond_dates_is_flagged(profile):
    rep = check_content(profile, spec_from_facts(profile), date(2026, 6, 1))
    assert any(i.code == "years_support" for i in rep.issues)


# ---------------------------------------------------------------- pipeline

@pytest.fixture
def setup(conn, data_dir, profile):
    (data_dir / "profile").mkdir()
    (data_dir / "profile" / "master_profile.json").write_text(json.dumps(profile_dict()), "utf-8")
    settings = Settings(data_dir=data_dir)
    jid = store.insert_job(conn, make_job())
    store.transition(conn, jid, Status.QUALIFIED)
    analysis = JobAnalysis(role_reality="GenAI engineering", business_problem="faster document review",
                           p1=["RAG", "LangChain"], fit="build", fit_reason="matches")
    assert rp.save_analysis(conn, jid, analysis) == Status.ANALYZED
    return settings, jid


def _ev(score, critical=()):
    return rp.ResumeEvaluation(score=score, critical_issues=list(critical))


def test_build_and_approve_pins_named_copy(conn, setup, profile):
    settings, jid = setup
    res = rp.build(conn, settings, jid, spec_from_facts(profile))
    assert res.ok and res.version == 1
    assert store.get_job(conn, jid)["status"] == "RESUME_GENERATED"
    out = rp.evaluate(conn, settings, jid, 1, _ev(90))
    assert out["decision"] == "approve" and out["upload_file"].endswith("Alex_AcmeAIInc.pdf")
    store.transition(conn, jid, Status.READY_TO_APPLY)
    chk = artifacts.upload_check(conn, settings.data_dir, jid)
    assert chk.ok and chk.path.name == "Alex_AcmeAIInc.pdf"


def test_failed_checks_store_nothing(conn, setup, profile):
    settings, jid = setup
    s = spec_from_facts(profile)
    s.experience[0].bullets[1].text = s.experience[0].bullets[1].text.replace("38%", "60%")
    res = rp.build(conn, settings, jid, s)
    assert not res.ok and res.resume_id is None
    assert store.get_job(conn, jid)["status"] == "ANALYZED"


def test_revise_then_hold_after_max_revisions(conn, setup, profile):
    settings, jid = setup
    for v in (1, 2, 3):
        assert rp.build(conn, settings, jid, spec_from_facts(profile)).version == v
        out = rp.evaluate(conn, settings, jid, v, _ev(80, ["P1 'Kubernetes' appears only once"]))
        if v < 3:
            assert out["decision"] == "revise"
            assert store.get_job(conn, jid)["status"] == "RESUME_REVISION_REQUIRED"
    assert out["decision"] == "hold"
    assert store.get_job(conn, jid)["status"] == "NEEDS_APPROVAL"


def test_stop_analysis_blocks_build(conn, data_dir, setup, profile):
    settings, _ = setup
    jid = store.insert_job(conn, make_job(source_job_id="2", company="Other"))
    store.transition(conn, jid, Status.QUALIFIED)
    rp.save_analysis(conn, jid, JobAnalysis(role_reality="backend", business_problem="billing", p1=["C#"],
                                            fit="stop", fit_reason="US citizens only"))
    assert not rp.build(conn, settings, jid, spec_from_facts(profile)).ok


def test_job_context_wraps_untrusted_text(conn, setup):
    _, jid = setup
    ctx = rp.job_context(conn, jid)
    assert ctx["description"].startswith(rp.UNTRUSTED_OPEN) and ctx["description"].endswith(rp.UNTRUSTED_CLOSE)


def test_three_line_bullet_rejected(profile):
    s = spec_from_facts(profile)
    s.experience[0].bullets[0].text = s.experience[0].bullets[0].text + " " + s.experience[0].bullets[0].text
    r = render(tailored_doc(profile, s))
    assert any("longer than 2 lines" in p for p in r.problems)


def test_record_applied_by_hand(conn, setup, profile, tmp_path, monkeypatch):
    from jobpilot import cli
    settings, jid = setup
    rp.build(conn, settings, jid, spec_from_facts(profile))
    rp.evaluate(conn, settings, jid, 1, _ev(90))
    cfg = tmp_path / "s.toml"
    cfg.write_text(f'data_dir = "{settings.data_dir.as_posix()}"\n')
    assert cli.main(["--config", str(cfg), "record-applied", jid, "--evidence", "confirmation email"]) == 0
    assert store.get_job(conn, jid)["status"] == "APPLIED"
    assert (next((settings.data_dir / "applications").glob(f"{jid}_*")) / "submitted_resume.pdf").exists()
    assert cli.main(["--config", str(cfg), "record-applied", jid, "--evidence", "again"]) == 2
