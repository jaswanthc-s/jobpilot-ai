import pytest

from jobpilot.filters import evaluate, experience_years, location_tier, role_check


def ev(desc, title="Machine Learning Engineer", loc="Dallas, TX", arr=None, **kw):
    return evaluate(title, desc, loc, arr, **kw)


@pytest.mark.parametrize("text", [
    "Applicants must be a U.S. citizen.",
    "US citizenship is required for this role.",
    "This position requires an active Top Secret clearance.",
    "Must be able to obtain and maintain a security clearance.",
    "Due to ITAR, candidates must be U.S. persons.",
    "We are unable to accept candidates on OPT or CPT.",
    "Green card holders only.",
])
def test_work_authorization_rejections(text):
    r = ev(f"Build models. {text}")
    assert not r.qualified, text


def test_negated_citizenship_is_not_a_rejection():
    assert ev("U.S. citizenship is not required. Build LLM apps.").qualified


def test_no_sponsorship_kept_with_flag():
    r = ev("We will not sponsor visas now or in the future. Build RAG systems.")
    assert r.qualified and any("sponsorship" in f for f in r.flags)


def test_opt_accepted_detected():
    r = ev("We welcome STEM OPT candidates. We participate in E-Verify.")
    assert r.opt_status == "accepted" and r.everify_status == "yes"


def test_unknown_opt_stays_unknown():
    assert ev("Build LLM systems with Python.").opt_status == "unknown"


@pytest.mark.parametrize("desc,req,qualified", [
    ("Requirements:\n5+ years of experience building ML systems", 5, True),
    ("Requirements:\n6+ years of professional software engineering experience", 6, False),
    ("3-5 years of experience in machine learning", 3, True),
    ("Minimum qualifications:\n4+ years experience with Python\nPreferred qualifications:\n8+ years of ML experience", 4, True),
    ("You have 7 years of experience. Ideally 10+ years in AI.", 7, False),
    ("Founded 30 years ago, our company builds AI.", None, True),
])
def test_experience(desc, req, qualified):
    r = ev(desc)
    assert r.required_years == req
    assert r.qualified is qualified


def test_preferred_only_does_not_reject():
    r = ev("Preferred qualifications:\n8+ years of experience in ML")
    assert r.qualified and r.preferred_years == 8 and r.required_years is None


@pytest.mark.parametrize("title,ok", [
    ("AI Engineer", True),
    ("Senior Machine Learning Engineer", True),
    ("Forward Deployed Engineer", True),
    ("Staff MLOps Engineer", True),
    ("Engineering Manager, ML", False),
    ("Director of AI", False),
    ("Lead AI Engineer", False),
    ("Account Executive, AI", False),
    ("Product Designer", False),
    ("Software Engineer, Payments", False),
])
def test_role_titles(title, ok):
    assert role_check(title, "payments service")[0] is ok


def test_software_role_with_real_ai_work():
    desc = ("Build LLM agents with LangChain. Own RAG retrieval and embeddings. Fine-tuning with PyTorch. "
            "Prompt evaluation for generative AI features. Machine learning pipelines. LLM serving.")
    assert role_check("Software Engineer", desc)[0]


@pytest.mark.parametrize("loc,arr,tier", [
    ("Irving, TX", None, 1), ("Plano, Texas", None, 1), ("Austin, TX", None, 2),
    ("Remote - US", "remote", 3), ("San Francisco, CA", None, 4), ("London, UK", None, 9),
    ("Toronto; New York", None, 4), (None, None, 5), ("Remote", "remote", 3),
])
def test_location_tiers(loc, arr, tier):
    assert location_tier(loc, arr)[0] == tier


def test_outside_us_rejected():
    assert not ev("Build models", loc="Bangalore, India").qualified


def test_years_in_quantitative_role_wording_counts_as_required():
    from jobpilot.filters import experience_years
    jd = ("You might thrive in this role if you have:\n\n"
          " - 7+ years in data science or a related quantitative role, with experience using analysis.\n")
    req, pref, ev = experience_years(jd)
    assert req == 7 and pref is None
