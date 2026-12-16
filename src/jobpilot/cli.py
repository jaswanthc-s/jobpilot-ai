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
    a = p.parse_args(argv)

    settings = load_settings(a.config)
    if a.cmd == "route":
        c = Router.from_file(ROOT / "config" / "model_routing.toml").choose(
            a.task_type, attempt=a.attempt, last_failure=a.last_failure, high_risk=a.high_risk)
        _out(c.__dict__)
        return 0

    conn = connect(settings.db_path)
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
