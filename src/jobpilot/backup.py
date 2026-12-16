"""Consistent database snapshots, copied to a backup folder (e.g. Google Drive for desktop).

Backups only ever add files to the destination; they never modify or delete
anything under data/. Secrets are never on disk, so nothing secret can sync.
"""
from __future__ import annotations

import shutil
import sqlite3
from pathlib import Path

from .db import transaction
from .util import iso, now, sha256_file

BACKUP_GLOBS = ["applications/**/*"]


def snapshot_db(conn: sqlite3.Connection, dest_dir: Path) -> Path:
    dest_dir.mkdir(parents=True, exist_ok=True)
    out = dest_dir / f"jobpilot-{now().strftime('%Y%m%dT%H%M%SZ')}.db"
    target = sqlite3.connect(out)
    try:
        conn.backup(target)  # online backup API: consistent even while writing
    finally:
        target.close()
    check = sqlite3.connect(out)
    try:
        if check.execute("PRAGMA integrity_check").fetchone()[0] != "ok":
            raise RuntimeError(f"snapshot {out} failed integrity check")
    finally:
        check.close()
    return out


def run_backup(conn: sqlite3.Connection, data_dir: Path, destination: Path, keep: int = 14) -> dict:
    destination = Path(destination)
    result = {"destination": str(destination), "files": 0, "snapshot": None}
    try:
        snap = snapshot_db(conn, destination / "db")
        result["snapshot"] = snap.name
        for pattern in BACKUP_GLOBS:
            for src in Path(data_dir).glob(pattern):
                if not src.is_file() or src.suffix in (".tmp",):
                    continue
                rel = src.relative_to(data_dir)
                dst = destination / rel
                if dst.exists() and sha256_file(dst) == sha256_file(src):
                    continue
                dst.parent.mkdir(parents=True, exist_ok=True)
                shutil.copy2(src, dst)
                if sha256_file(dst) != sha256_file(src):
                    raise RuntimeError(f"copy verification failed for {rel}")
                result["files"] += 1
        snaps = sorted((destination / "db").glob("jobpilot-*.db"))
        for old in snaps[:-keep] if keep > 0 else []:
            old.unlink()  # only our own old snapshots in the backup folder
        ok, detail = True, f"{result['files']} files, snapshot {snap.name}"
        digest = sha256_file(snap)
    except Exception as e:  # a failed backup must never touch local data
        ok, detail, digest = False, f"{type(e).__name__}: {e}", None
    with transaction(conn):
        conn.execute("INSERT INTO backups(at, destination, sha256, ok, detail) VALUES (?,?,?,?,?)",
                     (iso(), str(destination), digest, int(ok), detail))
    result.update(ok=ok, detail=detail)
    return result
