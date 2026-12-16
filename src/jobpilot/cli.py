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
            sources = [x for x in sources if x.name in wanted]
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
    elif a.cmd == "backup":
        dest = a.to or settings.backup.drive_folder
        if not dest:
            _out({"ok": False, "detail": "no backup folder configured"})
            return 1
        r = run_backup(conn, settings.data_dir, Path(dest), settings.backup.keep_snapshots)
        _out(r)
        return 0 if r["ok"] else 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
