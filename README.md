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
pip install -e ".[dev,email]"
copy config\settings.example.toml config\settings.toml
jobpilot init
pytest
```

## Every 2 hours (Windows Task Scheduler)
`powershell -ExecutionPolicy Bypass -File scripts\install_schedule.ps1` registers the task (runs while you are
signed in; a missed run happens once when the laptop wakes). Results: `data\logs\runs.jsonl`.
Remove it with `scripts\uninstall_schedule.ps1`. No Claude usage.

## Applying
**Laptop filler (Ashby, Greenhouse, Lever):** one-time `pip install -e .[fill]` (uses the Microsoft Edge that
ships with Windows; nothing else to download). Then:

    jobpilot fill JOB-20261216-0143

An Edge window opens with the form filled from your profile, your saved answers and the answers you approved in
`data\work\JOB-…\form_answers.json`, with the approved resume attached (checksum verified). The terminal lists
what it filled and what still needs you (consents, demographic questions, CAPTCHA). Review the window and click
Submit yourself; when the confirmation page appears the application is recorded as APPLIED. It never clicks
Submit, never signs in and keeps no cookies (a fresh browser every run).

**Hand upload:** `jobpilot resume ready JOB-…` (or "Ready to upload" on the job page) empties `data\upload\`,
copies only this job's approved PDF there and opens File Explorer on it.

**Claude in Chrome:** in Claude Code, "apply to JOB-…". The `apply-job` Skill fills the form in Chrome, stops for
sign-in, CAPTCHA and unknown answers, and shows you everything before Submit. Chrome extensions cannot attach
files, so you attach the resume from `data\upload\`.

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
| `jobpilot discover [--only NAMES]` | Check every enabled source once (no AI) |
| `jobpilot sources` | Source health: last run, outcomes, new jobs |
| `jobpilot queue` | Qualified jobs in rank order with explanations |
| `jobpilot add-linkedin URL --company … --title … --desc-file FILE` | Add a LinkedIn job from its link and pasted text |
| `jobpilot linkedin-searches` | Print your two LinkedIn search links |
| `jobpilot email setup` / `jobpilot email test` | Save the app password to Credential Manager / test read-only access |
| `jobpilot record-applied JOB-… --evidence "…" [--unconfirmed]` | Record an application you submitted yourself (keeps the uploaded copy) |
| `jobpilot apply start / pack / submitted / stop / question JOB-…` | Assisted application lifecycle (used by the `apply-job` Skill) |
| `jobpilot answer get "question" --job-id JOB-…` / `answer save …` | Saved application answers; unknown answers are asked, never guessed |
| `jobpilot inbox [--days N]` | Match recent job emails to applications (read-only) |
| `jobpilot scheduled-run` | Discovery + inbox + daily backup (what the 2-hour task runs) |
| `jobpilot jd JOB-…` | Job details; description wrapped as untrusted data |
| `jobpilot analysis save JOB-… FILE` / `show JOB-…` | Store or show the job-analyst result (P1/P2/P3, fit check) |
| `jobpilot resume facts` | Fact ids, skills, claimable skills, era dates for tailoring |
| `jobpilot resume base` | Render your base resume from the profile to check the template |
| `jobpilot resume check SPEC` | Truth + layout checks and a preview PDF (no database change) |
| `jobpilot resume build JOB-… SPEC` | Checks, then stores `resume_vN.pdf` with its checksum |
| `jobpilot resume evaluate JOB-… N REVIEW` | Records the reviewer's score; approve / revise / hold |

In Claude Code, ask: "tailor a resume for JOB-…". The `tailor-resume` Skill runs the job-analyst and
resume-reviewer subagents and the commands above.

## Data

Everything personal lives in `data/` (git-ignored): the database, `profile/`, and one folder per
job under `applications/JOB-YYYYMMDD-NNNN_Company_Title/`. No passwords, codes or cookies are
ever written by the app.

See `PROJECT_STATUS.md` for progress and `docs/adr/` for decisions.
