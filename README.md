# JobPilot AI

Personal, local-first assistant that finds AI/ML jobs, tailors a truthful PDF resume per job,
helps you apply, and keeps a searchable record of everything sent.

**How it fits together:** Claude Code (signed in with your Claude plan) runs the workflow
through Skills and subagents. This Python package is the deterministic core it calls:
SQLite storage, state machine, filters, dedup, ranking, PDF checks, checksums and backups.
Python never calls Claude, so there are no API costs.

## Setup (Windows 11 ARM64)

All dependencies are pure Python or ship native `win_arm64` wheels.

```powershell
py -3.13 -m venv .venv
.venv\Scripts\activate
pip install -e ".[dev]"
copy config\settings.example.toml config\settings.toml
jobpilot init
pytest
```

## Commands

| Command | What it does |
| --- | --- |
| `jobpilot init` | Create `data/jobpilot.db` and folders |
| `jobpilot status` | Jobs by status, open blockers, submission gates |
| `jobpilot show JOB-…` | One job with its event history |
| `jobpilot transition JOB-… STATUS [--evidence "…"]` | Validated status change |
| `jobpilot upload-check JOB-…` | Verifies the approved resume (job, folder, SHA-256) before upload |
| `jobpilot route TASK [--attempt N --last-failure X]` | Model/effort to request for an AI task |
| `jobpilot backup [--to DIR]` | Consistent DB snapshot + files to the backup folder |

## Data

Everything personal lives in `data/` (git-ignored): the database, `profile/`, and one folder per
job under `applications/JOB-YYYYMMDD-NNNN_Company_Title/`. No passwords, codes or cookies are
ever written by the app.

See `PROJECT_STATUS.md` for progress and `docs/adr/` for decisions.
