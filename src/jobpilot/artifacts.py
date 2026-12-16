"""Per-job folders and the resume integrity check that runs before every upload."""
from __future__ import annotations

import json
import re
import shutil
from dataclasses import dataclass
from pathlib import Path

from . import store
from .states import Status
from .util import iso, sha256_file


def job_dir(data_dir: Path, job_id: str, company: str, title: str) -> Path:
    slug = re.sub(r"[^A-Za-z0-9]+", "_", f"{company}_{title}").strip("_")[:60]
    d = Path(data_dir) / "applications" / f"{job_id}_{slug}"
    d.mkdir(parents=True, exist_ok=True)
    return d


def find_job_dir(data_dir: Path, job_id: str) -> Path:
    matches = list((Path(data_dir) / "applications").glob(f"{job_id}_*"))
    if len(matches) != 1:
        raise FileNotFoundError(f"expected exactly one folder for {job_id}, found {len(matches)}")
    return matches[0]


def _manifest(folder: Path) -> dict:
    path = folder / "manifest.json"
    return json.loads(path.read_text("utf-8")) if path.exists() else {}


def write_manifest(folder: Path, data: dict) -> None:
    path = folder / "manifest.json"
    current = json.loads(path.read_text("utf-8")) if path.exists() else {}
    current.update(data, updated_at=iso())
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(current, indent=2), "utf-8")
    tmp.replace(path)


def save_resume_version(conn, data_dir: Path, job_id: str, pdf_bytes: bytes) -> int:
    """Store a generated PDF as resume_vN.pdf inside the job's own folder and register it."""
    job = store.get_job(conn, job_id)
    folder = job_dir(data_dir, job_id, job["company"], job["title"])
    n = conn.execute("SELECT COALESCE(MAX(version),0)+1 FROM resume_versions WHERE job_id=?", (job_id,)).fetchone()[0]
    path = folder / f"resume_v{n}.pdf"
    if path.exists():
        raise FileExistsError(path)
    path.write_bytes(pdf_bytes)
    rel = path.relative_to(data_dir).as_posix()
    return store.register_resume(conn, job_id, rel, sha256_file(path))


def approve_and_pin(conn, data_dir: Path, resume_id: int, upload_name: str = "approved_resume.pdf") -> Path:
    """Approve a version and copy it byte-for-byte to the upload file name (e.g. Jaswanth_Acme.pdf)."""
    if Path(upload_name).name != upload_name or not upload_name.endswith(".pdf") or upload_name.startswith("resume_v"):
        raise ValueError(f"bad upload file name {upload_name!r}")
    store.approve_resume(conn, resume_id)
    row = conn.execute("SELECT * FROM resume_versions WHERE id = ?", (resume_id,)).fetchone()
    src = Path(data_dir) / row["pdf_path"]
    old = _manifest(src.parent).get("upload_file")
    if old and old != upload_name and (src.parent / old).exists():
        (src.parent / old).unlink()  # an earlier approval's copy; the versions themselves are kept
    dst = src.parent / upload_name
    shutil.copyfile(src, dst)
    write_manifest(src.parent, {"job_id": row["job_id"], "approved_resume_id": resume_id,
                                "approved_version": row["version"], "approved_sha256": row["sha256"],
                                "upload_file": upload_name})
    return dst


@dataclass
class UploadCheck:
    ok: bool
    path: Path | None
    sha256: str | None
    problems: list[str]


def upload_check(conn, data_dir: Path, job_id: str, *, allow_approved: bool = False) -> UploadCheck:
    """The only way the apply step may obtain a resume path.

    Verifies: job exists and is in an applying state, exactly one approved
    resume exists for THIS job, the file sits in THIS job's folder, and its
    bytes still hash to the approved SHA-256.
    """
    problems: list[str] = []
    job = store.get_job(conn, job_id)
    if job is None:
        return UploadCheck(False, None, None, [f"unknown job {job_id}"])
    ok_states = {Status.READY_TO_APPLY, Status.APPLYING}
    if allow_approved:
        ok_states.add(Status.RESUME_APPROVED)
    if Status(job["status"]) not in ok_states:
        problems.append(f"job status is {job['status']}")
    if store.has_submission(conn, job_id) and Status(job["status"]) != Status.APPLYING:
        problems.append("job already has a submission")
    resume = store.approved_resume(conn, job_id)
    if resume is None:
        return UploadCheck(False, None, None, problems + ["no approved resume"])
    if resume["job_id"] != job_id:
        problems.append("approved resume belongs to another job")
    path = (Path(data_dir) / resume["pdf_path"]).resolve()
    try:
        folder = find_job_dir(data_dir, job_id).resolve()
        if path.parent != folder:
            problems.append("resume file is outside this job's folder")
    except FileNotFoundError as e:
        problems.append(str(e))
    if not path.exists():
        problems.append("approved resume file is missing")
        return UploadCheck(False, None, None, problems)
    digest = sha256_file(path)
    if digest != resume["sha256"]:
        problems.append("checksum mismatch: file changed since approval")
    upload_name = _manifest(path.parent).get("upload_file", "approved_resume.pdf")
    pinned = path.parent / upload_name
    if pinned.exists() and sha256_file(pinned) != resume["sha256"]:
        problems.append(f"checksum mismatch: {upload_name} differs from the approved version")
    if not path.read_bytes()[:5] == b"%PDF-":
        problems.append("file is not a PDF")
    # Upload the pinned copy (it carries the recruiter-facing file name) once proven identical.
    final = pinned if pinned.exists() else path
    return UploadCheck(not problems, final if not problems else None, digest, problems)


def keep_submitted_copy(data_dir: Path, job_id: str, uploaded_path: Path) -> Path:
    dst = find_job_dir(data_dir, job_id) / "submitted_resume.pdf"
    if dst.exists():
        raise FileExistsError(f"{dst} already exists; submitted resumes are never overwritten")
    shutil.copyfile(uploaded_path, dst)
    return dst


UPLOAD_FOLDER = "upload"


def stage_for_upload(conn, data_dir: Path, job_id: str) -> UploadCheck:
    """Copy the verified approved resume into data/upload/, which only ever holds ONE file.

    The folder is emptied first, so the file you pick there is always this job's
    approved copy, never "the newest download". The copy is re-hashed after writing.
    """
    chk = upload_check(conn, data_dir, job_id, allow_approved=True)
    if not chk.ok:
        return chk
    folder = Path(data_dir) / UPLOAD_FOLDER
    folder.mkdir(parents=True, exist_ok=True)
    for old in folder.iterdir():
        if old.is_file():
            old.unlink()
    dst = folder / chk.path.name
    shutil.copyfile(chk.path, dst)
    (folder / "FOR_JOB.txt").write_text(
        f"{dst.name} is the approved resume for {job_id} (sha256 {chk.sha256}).\n"
        "This folder is emptied every time another job is staged.\n", "utf-8")
    if sha256_file(dst) != chk.sha256:
        dst.unlink()
        return UploadCheck(False, None, None, ["staged copy does not match the approved checksum"])
    return UploadCheck(True, dst, chk.sha256, [])


def reveal(path: Path) -> bool:
    """Open the file manager with the file selected (Windows); returns False elsewhere."""
    import os
    import subprocess
    if os.name != "nt":
        return False
    subprocess.Popen(["explorer", "/select,", str(Path(path).resolve())])
    return True
