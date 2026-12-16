"""Form filler: planning rules (no browser) and real fills of Ashby/Greenhouse/Lever-shaped pages."""
from pathlib import Path

import pytest

from jobpilot import answers, formfill
from conftest import MINI_PDF

FORMS = Path(__file__).parent / "fixtures" / "forms"


def make_pack(tmp_path, upload_ok=True):
    pdf = tmp_path / "Alex_Acme.pdf"
    pdf.write_bytes(MINI_PDF)
    return {
        "job": {"id": "JOB-1", "company": "Acme AI, Inc.", "title": "ML Engineer"},
        "upload": {"ok": upload_ok, "path": str(pdf) if upload_ok else None,
                   "problems": [] if upload_ok else ["no approved resume"]},
        "applicant": {"legal_name": "Alex Quinn Rivera", "preferred_name": None, "email": "alex@example.com",
                      "phone": "+1 555 010 0000", "location": "Irving, Texas, United States",
                      "linkedin_url": "https://www.linkedin.com/in/alex-example", "github_url": None,
                      "portfolio_url": None, "current_employer": "Example Bank", "current_title": "AI Engineer"},
    }


def save(conn, q, a, category="general"):
    answers.save_answer(conn, question=q, answer=a, category=category)


# ---------------------------------------------------------------- pure rules

def test_profile_name_parts():
    v = formfill.profile_values({"legal_name": "Alex Quinn Rivera"})
    assert (v["first"], v["middle"], v["last"]) == ("Alex", "Quinn", "Rivera")


def test_standard_keys_and_long_questions():
    assert formfill.standard_key("First Name") == "first"
    assert formfill.standard_key("Name") == "full"
    assert formfill.standard_key("LinkedIn Profile") == "linkedin"
    assert formfill.standard_key("Phone Number") == "phone"
    long_q = "Please describe how you would design an email classification pipeline for a large customer " * 2
    assert formfill.standard_key(long_q) is None


def test_match_option_needs_exactly_one():
    opts = [{"id": "1", "text": "Yes"}, {"id": "2", "text": "No"}]
    assert formfill.match_option("no", opts)["id"] == "2"
    assert formfill.match_option("Maybe", opts) is None
    long_opts = [{"id": "a", "text": "Yes, I am authorized"}, {"id": "b", "text": "No, I am not"}]
    assert formfill.match_option("Yes", long_opts)["id"] == "a"
    two = [{"id": "a", "text": "Yes, now"}, {"id": "b", "text": "Yes, later"}]
    assert formfill.match_option("Yes", two) is None


def test_plan_never_guesses(conn, tmp_path):
    fields = [{"id": "f1", "kind": "textarea", "label": "Why do you want to work here?", "required": True,
               "options": []},
              {"id": "f2", "kind": "radio", "label": "Are you a veteran?", "required": False,
               "options": [{"id": "o1", "text": "Yes"}, {"id": "o2", "text": "No"}]}]
    p = formfill.plan(fields, make_pack(tmp_path), conn)
    assert p.actions == []
    assert p.unresolved[0]["label"].startswith("Why do you") and p.skipped[0]["label"] == "Are you a veteran?"


def test_plan_demographic_needs_confirmation(conn, tmp_path):
    save(conn, "Gender", "Female", category="demographic")
    f = [{"id": "g", "kind": "select", "label": "Gender", "required": True,
          "options": [{"id": "1", "text": "Male"}, {"id": "2", "text": "Female"}]}]
    p = formfill.plan(f, make_pack(tmp_path), conn)
    assert not p.actions and "confirmation" in p.unresolved[0]["reason"]


def test_plan_no_resume_when_upload_check_failed(conn, tmp_path):
    f = [{"id": "r", "kind": "file", "label": "Resume", "required": True, "options": []}]
    p = formfill.plan(f, make_pack(tmp_path, upload_ok=False), conn)
    assert not p.actions and "approved resume" in p.unresolved[0]["reason"]


def test_autofill_upload_is_skipped(conn, tmp_path):
    f = [{"id": "a", "kind": "file", "label": "Autofill from resume", "required": False, "options": []},
         {"id": "r", "kind": "file", "label": "Resume", "required": True, "options": []},
         {"id": "n", "kind": "text", "label": "Name", "required": True, "options": []}]
    p = formfill.plan(f, make_pack(tmp_path), conn)
    assert [a.field_id for a in p.actions] == ["r", "n"]


def test_confirmation_and_urls():
    assert formfill.confirmation_text("Header\nThank you for applying to Acme!\n") == "Thank you for applying to Acme!"
    assert formfill.confirmation_text("Apply for this job") is None
    assert formfill.application_url("https://jobs.ashbyhq.com/acme/123") == "https://jobs.ashbyhq.com/acme/123/application"
    assert formfill.application_url("https://jobs.lever.co/acme/abc") == "https://jobs.lever.co/acme/abc/apply"
    gh = "https://job-boards.greenhouse.io/acme/jobs/1"
    assert formfill.application_url(gh) == gh


# ---------------------------------------------------------------- real browser

pw = pytest.importorskip("playwright.sync_api")


@pytest.fixture(scope="module")
def browser():
    with pw.sync_playwright() as p:
        import glob
        try:
            b = p.chromium.launch()
        except Exception as e:  # bundled browser missing: try a preinstalled Chromium
            found = sorted(glob.glob("/opt/pw-browsers/chromium-*/chrome-linux*/chrome"))
            if not found:
                pytest.skip(f"no Chromium: {e}")
            b = p.chromium.launch(executable_path=found[-1])
        yield b
        b.close()


def open_form(browser, name):
    page = browser.new_page()
    page.goto((FORMS / name).as_uri())
    return page


def by_label(res, text):
    return next(f for f in res.filled if f["label"].startswith(text))


def test_ashby_shaped_form(conn, tmp_path, browser):
    save(conn, "Are you authorized to work in the country you currently reside in?", "Yes", "work_authorization")
    save(conn, "Do you, now or in the future, require sponsorship to work in the US?", "No", "sponsorship")
    page = open_form(browser, "ashby.html")
    res = formfill.fill_page(page, make_pack(tmp_path), conn,
                             {answers.question_key("Tell us about a project you shipped."): "A RAG pipeline."})
    assert res.problems == [], res.problems
    assert by_label(res, "Name")["value"] == "Alex Quinn Rivera"
    assert by_label(res, "Location")["value"].startswith("Irving")
    assert by_label(res, "Resume")["value"] == "Alex_Acme.pdf"
    assert page.input_value("#loc") == "Irving, Texas, United States"
    assert page.is_checked("#a1") and page.is_checked("#s2")
    assert page.input_value("#q1") == "A RAG pipeline."
    assert [u["label"] for u in res.unresolved] == ["What is your favorite color?"]
    assert page.evaluate("document.querySelector('#_systemfield_resume').files[0].name") == "Alex_Acme.pdf"
    # It never clicks Submit: the page still shows the form.
    assert formfill.confirmation_text(page.inner_text("body")) is None
    page.click("text=Submit Application")
    assert formfill.wait_for_confirmation(page, timeout_s=5) == "Thank you for applying!"


def test_greenhouse_shaped_form(conn, tmp_path, browser):
    save(conn, "Will you now or in the future require sponsorship?", "No", "sponsorship")
    page = open_form(browser, "greenhouse.html")
    res = formfill.fill_page(page, make_pack(tmp_path), conn)
    assert res.problems == [], res.problems
    assert page.input_value("#first_name") == "Alex" and page.input_value("#last_name") == "Rivera"
    assert page.input_value("#q_spon") == "0"
    assert page.input_value("#q_gender") == ""                      # never inferred
    assert page.evaluate("document.querySelector('#resume').files.length") == 1
    assert page.evaluate("document.querySelector('#cover_letter').files.length") == 0
    assert any(u["label"].startswith("I agree") for u in res.unresolved)   # consent stays with the owner
    assert not page.is_checked("#consent")


def test_lever_shaped_form(conn, tmp_path, browser):
    save(conn, "Are you willing to relocate?", "Yes", "relocation")
    page = open_form(browser, "lever.html")
    res = formfill.fill_page(page, make_pack(tmp_path), conn)
    assert res.problems == [], res.problems
    assert page.input_value("input[name=name]") == "Alex Quinn Rivera"
    assert page.input_value("input[name=org]") == "Example Bank"
    assert page.is_checked("input[value=Yes]")
    assert page.evaluate("document.querySelector('input[name=resume]').files[0].name") == "Alex_Acme.pdf"
    assert res.unresolved == []


def test_ashby_autofill_input_left_alone(conn, tmp_path, browser):
    page = open_form(browser, "ashby.html")
    formfill.fill_page(page, make_pack(tmp_path), conn)
    assert page.evaluate("document.querySelector('#af').files.length") == 0
    assert page.evaluate("document.querySelector('#_systemfield_resume').files.length") == 1


def test_fill_cli_unknown_job(tmp_path, capsys):
    from jobpilot import cli
    cfg = tmp_path / "settings.toml"
    cfg.write_text(f'data_dir = "{(tmp_path / "data").as_posix()}"\n', "utf-8")
    assert cli.main(["--config", str(cfg), "fill", "JOB-NOPE"]) == 1
    assert "unknown job" in capsys.readouterr().out
