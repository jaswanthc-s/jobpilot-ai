"""`jobpilot` command. Claude Code Skills call these commands; they print JSON."""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from . import artifacts, store
from .backup import run_backup
from .config import ROOT, load_settings
from .db import connect
from .routing import Router
from .states import Status


def _out(obj) -> None:
    print(json.dumps(obj, indent=2, default=str))


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(prog="jobpilot")
    p.add_argument("--config", help="path to settings.toml")
    sub = p.add_subparsers(dest="cmd", required=True)
    sub.add_parser("init", help="create the database and data folders")
    sub.add_parser("status", help="counts by status, open blockers, gates")
    sj = sub.add_parser("show", help="show one job")
    sj.add_argument("job_id")
    st = sub.add_parser("transition", help="move a job to a new status")
    st.add_argument("job_id")
    st.add_argument("target", choices=[s.value for s in Status])
    st.add_argument("--evidence")
    st.add_argument("--actor", default="user")
    uc = sub.add_parser("upload-check", help="verify the approved resume before upload")
    uc.add_argument("job_id")
    rt = sub.add_parser("route", help="which model/effort to request for a task")
    rt.add_argument("task_type")
    rt.add_argument("--attempt", type=int, default=1)
    rt.add_argument("--last-failure")
    rt.add_argument("--high-risk", action="store_true")
    bk = sub.add_parser("backup", help="snapshot database and files to the backup folder")
    bk.add_argument("--to", help="override destination folder")
    dc = sub.add_parser("discover", help="check every enabled source once (no AI)")
    dc.add_argument("--only", help="comma-separated source names, e.g. greenhouse:anthropic")
    sub.add_parser("sources", help="source health: last run, outcome, counts")
    sub.add_parser("queue", help="qualified jobs in rank order")
    li = sub.add_parser("add-linkedin", help="add a LinkedIn job from its link and pasted text")
    li.add_argument("url")
    li.add_argument("--company", required=True)
    li.add_argument("--title", required=True)
    li.add_argument("--location")
    li.add_argument("--desc-file", required=True, help="text file with the pasted job description")
    li.add_argument("--apply-url", help="official employer application URL, if shown")
    li.add_argument("--applicants", type=int)
    li.add_argument("--easy-apply", action="store_true")
    sub.add_parser("linkedin-searches", help="print your two LinkedIn search links to open in the browser")
    db_ = sub.add_parser("dashboard", help="open the local dashboard at http://127.0.0.1:8765")
    db_.add_argument("--port", type=int, default=8765)
    db_.add_argument("--no-browser", action="store_true")
    em = sub.add_parser("email", help="job inbox (read-only IMAP)")
    em.add_argument("action", choices=["setup", "test"])
    ra = sub.add_parser("record-applied", help="record an application you submitted yourself")
    ra.add_argument("job_id")
    ra.add_argument("--evidence", required=True,
                    help="what confirms it, e.g. 'Greenhouse confirmation email 2026-12-16 14:55'")
    ra.add_argument("--unconfirmed", action="store_true",
                    help="you clicked submit but saw no confirmation yet")
    ap_ = sub.add_parser("apply", help="assisted applying: pack, start, submitted, stop, question")
    ap_.add_argument("action", choices=["pack", "start", "submitted", "stop", "question"])
    ap_.add_argument("job_id")
    ap_.add_argument("--evidence", help="submitted: what confirmed it (omit if nothing confirmed it yet)")
    ap_.add_argument("--kind", default="input", help="stop: input | verification | approval | blocked | failed")
    ap_.add_argument("--reason", help="stop: why")
    ap_.add_argument("--text", help="question: the exact question text")
    ap_.add_argument("--choices", help="question: options separated by |")
    fl = sub.add_parser("fill", help="open the application in a visible browser, fill it and attach the resume "
                                     "(you review and click Submit)")
    fl.add_argument("job_id")
    fl.add_argument("--browser", default=None, help="msedge (default on Windows) | chrome | chromium")
    fl.add_argument("--url", help="application page if different from the job's apply URL")
    fl.add_argument("--answers", help="owner-approved answers JSON (default data/work/JOB/form_answers.json)")
    fl.add_argument("--wait", type=int, default=60, help="minutes to watch for the confirmation page")
    an_ = sub.add_parser("answer", help="saved application answers (never guessed)")
    an_.add_argument("action", choices=["get", "save", "list", "import"])
    an_.add_argument("question", nargs="?", help="get/save: question text; import: JSON file")
    an_.add_argument("answer", nargs="?")
    an_.add_argument("--job-id", dest="job_id")
    an_.add_argument("--company")
    an_.add_argument("--scope", default="global", choices=["global", "employer", "job"])
    an_.add_argument("--category", default="general")
    an_.add_argument("--context")
    ib = sub.add_parser("inbox", help="match recent job emails to applications (read-only)")
    ib.add_argument("--days", type=int, default=3)
    sub.add_parser("scheduled-run", help="discovery + inbox + daily backup (what the 2-hour task runs)")
    jd = sub.add_parser("jd", help="job details and description (wrapped as untrusted data)")
    jd.add_argument("job_id")
    an = sub.add_parser("analysis", help="store or show a job-analyst result")
    an.add_argument("action", choices=["save", "show"])
    an.add_argument("job_id")
    an.add_argument("file", nargs="?")
    an.add_argument("--model")
    rs = sub.add_parser("resume", help="resume pipeline: facts, base, check, build, evaluate, ready")
    rs.add_argument("action", choices=["facts", "base", "check", "build", "evaluate", "ready"])
    rs.add_argument("args", nargs="*",
                    help="check FILE | build JOB FILE | evaluate JOB VERSION FILE | ready JOB")
    rs.add_argument("--no-open", action="store_true", help="ready: do not open File Explorer")
    rs.add_argument("--out", help="where to write the preview PDF (check/base)")
    rs.add_argument("--model")
    rs.add_argument("--allow-stop", action="store_true", help="build even though the analysis said stop")
    a = p.parse_args(argv)

    if a.cmd == "linkedin-searches":
        from .intake import LINKEDIN_SEARCHES
        print("\n".join(LINKEDIN_SEARCHES))
        return 0
    if a.cmd == "dashboard":
        from .dashboard import serve
        print(f"Starting JobPilot dashboard on http://127.0.0.1:{a.port} ...", flush=True)
        serve(a.port, open_browser=not a.no_browser)
        return 0
    if a.cmd == "email":
        from . import email_inbox
        if a.action == "setup":
            import getpass
            address = input("Job-search Gmail address: ").strip()
            pw = getpass.getpass("16-letter app password (input hidden): ")
            email_inbox.save_credentials(address, pw)
            _out({"saved_to": "OS credential store", "address": address})
        else:
            msgs = email_inbox.fetch_recent()
            newest = max(msgs, key=lambda m: m.received_at or 0, default=None) if msgs else None
            _out({"messages_last_2_days": len(msgs), "newest_subject": newest.subject if newest else None,
                  "by_category": {c: sum(1 for m in msgs if m.category == c) for c in {m.category for m in msgs}}})
        return 0

    settings = load_settings(a.config)
    if a.cmd == "route":
        c = Router.from_file(ROOT / "config" / "model_routing.toml").choose(
            a.task_type, attempt=a.attempt, last_failure=a.last_failure, high_risk=a.high_risk)
        _out(c.__dict__)
        return 0

    conn = connect(settings.db_path)
    from .dashboard import effective_settings
    settings = effective_settings(conn, settings)  # dashboard switches (pause, dry run, submission) win
    if a.cmd == "init":
        (settings.data_dir / "applications").mkdir(parents=True, exist_ok=True)
        (settings.data_dir / "profile").mkdir(parents=True, exist_ok=True)
        _out({"db": str(settings.db_path), "schema_version": conn.execute("PRAGMA user_version").fetchone()[0]})
    elif a.cmd == "status":
        counts = {r["status"]: r["n"] for r in conn.execute("SELECT status, COUNT(*) n FROM jobs GROUP BY status")}
        blockers = conn.execute("SELECT COUNT(*) FROM blockers WHERE status='open'").fetchone()[0]
        _out({"jobs": counts, "open_blockers": blockers, "paused": settings.run.paused,
              "dry_run": settings.run.dry_run, "may_submit": settings.may_submit})
    elif a.cmd == "show":
        job = store.get_job(conn, a.job_id)
        if job is None:
            _out({"error": f"unknown job {a.job_id}"})
            return 1
        events = [dict(r) for r in conn.execute("SELECT * FROM job_events WHERE job_id=? ORDER BY id", (a.job_id,))]
        _out({"job": dict(job), "events": events})
    elif a.cmd == "transition":
        _out({"job_id": a.job_id, "status": store.transition(conn, a.job_id, Status(a.target),
                                                               actor=a.actor, evidence=a.evidence)})
    elif a.cmd == "upload-check":
        r = artifacts.upload_check(conn, settings.data_dir, a.job_id)
        _out({"ok": r.ok, "path": r.path, "sha256": r.sha256, "problems": r.problems})
        return 0 if r.ok else 2
    elif a.cmd == "discover":
        from . import discovery
        from .sources import build_sources
        sources = build_sources(ROOT / "config" / "sources.toml")
        if a.only:
            wanted = set(a.only.split(","))
            sources = [x for x in sources if x.name in wanted or x.name.split(":", 1)[-1] in wanted]
        r = discovery.run(conn, settings, sources)
        _out({"ok": r.ok, "skipped": r.skipped_reason, "new_jobs": len(r.new_jobs),
              "qualified_new": r.qualified, "sources": r.sources})
        return 0 if r.ok else 1
    elif a.cmd == "sources":
        rows = conn.execute(
            "SELECT source, MAX(started_at) last_run, "
            "SUM(outcome='ok') ok_runs, SUM(outcome='failed') failed_runs, SUM(outcome='restricted') restricted_runs, "
            "SUM(new_jobs) new_jobs, (SELECT outcome FROM source_runs r2 WHERE r2.source=r.source ORDER BY id DESC LIMIT 1) last_outcome "
            "FROM source_runs r GROUP BY source ORDER BY source").fetchall()
        _out([dict(x) for x in rows])
    elif a.cmd == "queue":
        rows = conn.execute("SELECT id, company, title, location, rank_explanation FROM jobs "
                            "WHERE status='QUALIFIED' ORDER BY rank_key LIMIT 50").fetchall()
        _out([dict(x) for x in rows])
    elif a.cmd == "add-linkedin":
        from . import discovery
        from .intake import from_linkedin
        job = from_linkedin(a.url, company=a.company, title=a.title, location=a.location,
                            description=Path(a.desc_file).read_text("utf-8"), official_apply_url=a.apply_url,
                            applicant_count=a.applicants, easy_apply=a.easy_apply)
        job_id, is_new, qualified = discovery.ingest(conn, job, settings, discovery.load_skills(settings))
        row = store.get_job(conn, job_id)
        _out({"job_id": job_id, "new": is_new, "status": row["status"], "rank": row["rank_explanation"]})
    elif a.cmd == "record-applied":
        from . import apply as ap
        try:
            st = ap.start(conn, settings, a.job_id)
            res = ap.submitted(conn, settings, a.job_id, None if a.unconfirmed else a.evidence)
        except (ap.ApplyError, store.TransitionError, store.DuplicateSubmissionError) as e:
            _out({"ok": False, "error": str(e)})
            return 2
        if a.unconfirmed:
            store.add_note(conn, a.job_id, f"owner: {a.evidence}", actor="owner")
        _out({"ok": True, **res, "resume_sha256": st["sha256"]})
    elif a.cmd == "fill":
        return _fill(a, conn, settings)
    elif a.cmd == "apply":
        from . import apply as ap
        try:
            if a.action == "pack":
                _out(ap.pack(conn, settings, a.job_id))
            elif a.action == "start":
                _out(ap.start(conn, settings, a.job_id))
            elif a.action == "submitted":
                _out(ap.submitted(conn, settings, a.job_id, a.evidence))
            elif a.action == "stop":
                _out(ap.stop(conn, a.job_id, a.reason or "stopped", a.kind))
            elif a.action == "question":
                _out(ap.open_question(conn, a.job_id, a.text, a.choices.split("|") if a.choices else None))
        except (ap.ApplyError, store.TransitionError, store.DuplicateSubmissionError) as e:
            _out({"ok": False, "error": str(e)})
            return 2
    elif a.cmd == "answer":
        from . import answers
        if a.action == "list":
            _out(answers.list_answers(conn))
            return 0
        if a.action == "import":
            _out({"imported": answers.import_answers(conn, json.loads(Path(a.question).read_text("utf-8")))})
            return 0
        if a.action == "get":
            job = store.get_job(conn, a.job_id)
            r = answers.lookup(conn, question=a.question, job_id=a.job_id, company=job["company"] if job else "",
                               context_note=a.context)
            _out(r.__dict__)
            return 0 if r.answer is not None and not r.needs_confirmation else 3
        answers.save_answer(conn, question=a.question, answer=a.answer, scope=a.scope,
                            scope_key=a.job_id or a.company or "", category=a.category, context_note=a.context)
        _out({"saved": True, "scope": a.scope})
    elif a.cmd == "inbox":
        from . import email_inbox, inbox
        from datetime import timedelta
        r = inbox.process(conn, email_inbox.fetch_recent(timedelta(days=a.days)))
        _out(r.__dict__)
    elif a.cmd == "scheduled-run":
        from . import scheduler
        r = scheduler.run(conn, settings)
        _out({k: v for k, v in r.items() if k != "trace"})
        return 0 if r["ok"] else 1
    elif a.cmd in ("jd", "analysis", "resume"):
        return _resume_cmds(a, conn, settings)
    elif a.cmd == "backup":
        dest = a.to or settings.backup.drive_folder
        if not dest:
            _out({"ok": False, "detail": "no backup folder configured"})
            return 1
        r = run_backup(conn, settings.data_dir, Path(dest), settings.backup.keep_snapshots)
        _out(r)
        return 0 if r["ok"] else 1
    return 0


def _resume_cmds(a, conn, settings) -> int:
    from . import resume_pipeline as rp
    from .resume_check import ERA, experience_months
    from .resume_spec import JobAnalysis, ResumeSpec

    if a.cmd == "jd":
        _out(rp.job_context(conn, a.job_id))
        return 0
    if a.cmd == "resume" and a.action == "ready":
        from . import artifacts
        if len(a.args) != 1:
            _out({"error": "usage: jobpilot resume ready JOB_ID"})
            return 2
        r = artifacts.stage_for_upload(conn, settings.data_dir, a.args[0])
        opened = bool(r.ok and not a.no_open and artifacts.reveal(r.path))
        _out({"ok": r.ok, "file": str(r.path) if r.path else None, "sha256": r.sha256,
              "problems": r.problems, "explorer_opened": opened})
        return 0 if r.ok else 1
    if a.cmd == "analysis":
        if a.action == "show":
            an = rp.latest_analysis(conn, a.job_id)
            _out(an.model_dump() if an else {"error": "no analysis"})
            return 0 if an else 1
        analysis = JobAnalysis.model_validate_json(Path(a.file).read_text("utf-8"))
        _out({"job_id": a.job_id, "status": rp.save_analysis(conn, a.job_id, analysis, a.model), "fit": analysis.fit})
        return 0
    args = a.args
    if a.action == "facts":
        prof = rp.load_profile(settings)
        _out({"facts": prof.fact_index(),
              "roles": [{"ref": f"emp{i}", "employer": e.employer, "title": e.title, "start": e.start, "end": e.end}
                        for i, e in enumerate(prof.employment)],
              "project_locked": [p.name for p in prof.projects], "base_summary": prof.summary,
              "skills": prof.skills, "skill_groups": [g.model_dump() for g in prof.skill_groups],
              "claimable_skills": [c.model_dump() for c in prof.claimable_skills],
              "experience_months": experience_months(prof), "era_dates": ERA})
        return 0
    if a.action == "base":
        res = rp.check_base(rp.load_profile(settings))
        out = Path(a.out or settings.data_dir / "profile" / "base_resume_rendered.pdf")
        if res.pdf:
            out.write_bytes(res.pdf)
        _out({**res.summary(), "preview": str(out) if res.pdf else None})
        return 0 if res.ok else 2
    if a.action == "check":
        spec = ResumeSpec.model_validate_json(Path(args[0]).read_text("utf-8"))
        res = rp.check(rp.load_profile(settings), spec)
        out = Path(a.out or Path(args[0]).with_suffix(".preview.pdf"))
        if res.pdf:
            out.write_bytes(res.pdf)
        _out({**res.summary(), "preview": str(out) if res.pdf else None})
        return 0 if res.ok else 2
    if a.action == "build":
        spec = ResumeSpec.model_validate_json(Path(args[1]).read_text("utf-8"))
        res = rp.build(conn, settings, args[0], spec, allow_stop=a.allow_stop)
        _out(res.summary())
        return 0 if res.ok else 2
    if a.action == "evaluate":
        ev = rp.ResumeEvaluation.model_validate_json(Path(args[2]).read_text("utf-8"))
        _out(rp.evaluate(conn, settings, args[0], int(args[1]), ev, a.model))
        return 0
    return 1


if __name__ == "__main__":
    sys.exit(main())


def _fill(a, conn, settings) -> int:
    """Visible-browser filler. Never clicks Submit; records the application only from a confirmation page."""
    import os
    from . import apply as ap, formfill
    from .states import Status
    try:
        from playwright.sync_api import sync_playwright
    except ImportError:
        _out({"error": "Playwright is not installed. Run: pip install -e .[fill]"})
        return 2
    job = store.get_job(conn, a.job_id)
    if job is None:
        _out({"error": f"unknown job {a.job_id}"})
        return 1
    if Status(job["status"]) != Status.APPLYING:
        try:
            ap.start(conn, settings, a.job_id)
        except ap.ApplyError as e:
            _out({"error": str(e)})
            return 1
    pack = ap.pack(conn, settings, a.job_id)
    if not pack["upload"]["ok"]:
        _out({"error": "upload check failed", "problems": pack["upload"]["problems"]})
        return 1
    url = formfill.application_url(a.url or pack["job"]["apply_url"] or "")
    if not url.startswith("https://"):
        _out({"error": f"no https application URL for {a.job_id}"})
        return 1
    ans_path = Path(a.answers) if a.answers else settings.data_dir / "work" / a.job_id / "form_answers.json"
    form_answers = formfill.load_form_answers(ans_path)
    channel = a.browser or ("msedge" if os.name == "nt" else None)
    with sync_playwright() as pw:
        # A fresh browser context every time: no cookies or sessions are kept on disk.
        browser = pw.chromium.launch(headless=False, channel=None if channel in (None, "chromium") else channel)
        page = browser.new_context(viewport=None).new_page()
        page.goto(url, wait_until="domcontentloaded")
        page.wait_for_timeout(2500)
        res = formfill.fill_page(page, pack, conn, form_answers)
        report = {"job_id": a.job_id, "url": res.url, "filled": res.filled,
                  "needs_you": res.unresolved, "left_empty_optional": res.skipped, "problems": res.problems,
                  "captcha_visible": res.captcha, "gates": pack["gates"],
                  "next": "Review the browser window, complete anything under needs_you, then click "
                          f"{(res.submit_button or ['Submit'])[0]!r} yourself. Leave this window open: the "
                          "application is recorded when the confirmation page appears."}
        _out(report)
        hit = formfill.wait_for_confirmation(page, timeout_s=a.wait * 60)
        if hit:
            r = ap.submitted(conn, settings, a.job_id, f"Confirmation page {page.url}: {hit}")
            _out({"recorded": r})
        else:
            _out({"recorded": None, "note": "No confirmation page seen. If you submitted, run "
                  f"`jobpilot apply submitted {a.job_id} --evidence \"...\"`; if not, "
                  f"`jobpilot apply stop {a.job_id} --kind approval --reason \"...\"`."})
        try:
            browser.close()
        except Exception:
            pass
    return 0
