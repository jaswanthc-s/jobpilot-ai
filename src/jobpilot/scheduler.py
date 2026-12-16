"""What Windows Task Scheduler runs every 2 hours. No Claude usage.

1. Discovery over every enabled source (skipped when paused).
2. Job inbox check, if the email app password is set up.
3. Backup to the configured folder, at most once a day.
Each step is isolated: one failing never stops the others. A JSON line per run goes to
data/logs/runs.jsonl (no email bodies, no codes, no secrets).
"""
from __future__ import annotations

import json
import traceback
from datetime import timedelta
from pathlib import Path

from .config import ROOT, Settings
from .redact import redact
from .util import iso, now


def _step(out: dict, name: str, fn) -> None:
    try:
        out[name] = fn()
    except Exception as e:  # recorded, never raised: the next step still runs
        out[name] = {"ok": False, "error": redact(f"{type(e).__name__}: {e}")[:500]}
        out.setdefault("errors", []).append(name)
        out.setdefault("trace", {})[name] = redact(traceback.format_exc())[-1500:]


def run(conn, settings: Settings, *, sources=None, fetch_mail=None, today=None) -> dict:
    out: dict = {"started_at": iso()}

    def discover():
        from . import discovery
        from .sources import build_sources
        srcs = sources if sources is not None else build_sources(ROOT / "config" / "sources.toml")
        r = discovery.run(conn, settings, srcs)
        return {"ok": r.ok, "skipped": r.skipped_reason, "new_jobs": len(r.new_jobs),
                "qualified_new": len(r.qualified),
                "failed_sources": [k for k, v in r.sources.items() if v.get("outcome") != "ok"]}

    def inbox():
        from . import inbox as ib
        if fetch_mail is None:
            from . import email_inbox
            try:
                msgs = email_inbox.fetch_recent(timedelta(days=3))
            except RuntimeError as e:  # not set up
                return {"ok": True, "skipped": str(e)}
        else:
            msgs = fetch_mail()
        r = ib.process(conn, msgs)
        return {"ok": True, "checked": r.checked, "new": r.new, "matched": r.matched,
                "unmatched_job_mail": r.unmatched_job_mail}

    def backup():
        if not settings.backup.drive_folder:
            return {"ok": True, "skipped": "no backup folder configured"}
        last = conn.execute("SELECT MAX(at) FROM backups WHERE ok=1").fetchone()[0]
        if last and last > iso(now() - timedelta(hours=20)):
            return {"ok": True, "skipped": "backed up in the last 20 hours"}
        from .backup import run_backup
        return run_backup(conn, settings.data_dir, Path(settings.backup.drive_folder), settings.backup.keep_snapshots)

    _step(out, "discovery", discover)
    _step(out, "inbox", inbox)
    _step(out, "backup", backup)
    out["finished_at"] = iso()
    out["ok"] = not out.get("errors")
    log = settings.data_dir / "logs" / "runs.jsonl"
    log.parent.mkdir(parents=True, exist_ok=True)
    with log.open("a", encoding="utf-8") as f:
        f.write(json.dumps({k: v for k, v in out.items() if k != "trace"}, default=str) + "\n")
    if out.get("trace"):
        with (log.parent / "errors.log").open("a", encoding="utf-8") as f:
            for k, v in out["trace"].items():
                f.write(f"--- {out['started_at']} {k}\n{v}\n")
    return out
