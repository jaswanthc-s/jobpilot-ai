# ADR 0001: Claude Code orchestrates; Python is a deterministic toolbox

Date: 2026-12-16. Status: accepted (approved by the owner).

## Context
The owner requires using an existing Claude plan with no API spending. Signed-in Claude Code
(interactive, `claude -p`, Desktop scheduled tasks) draws on plan limits; there is no supported way
for custom Python code to call Claude with plan credentials. Target laptop is Windows 11 ARM64.

## Decision
- Claude Code runs the workflow through 3 Skills (`discover-and-triage`, `tailor-resume`, `apply-job`)
  and 2 subagents (`job-analyst`, `resume-reviewer`) with model/effort in frontmatter.
- Python package `jobpilot` owns all state and deterministic steps, exposed as a CLI.
- Dashboard: FastAPI + server-rendered HTML (Streamlit needs pyarrow, no win_arm64 wheel).
- PDF: ReportLab + pypdf (PyMuPDF has no win_arm64 wheel).
- Discovery: official ATS APIs (Greenhouse, Lever, Ashby), employer alert emails, manual import.
  No LinkedIn or Wellfound automation.
- Applications: Claude in Chrome, sequential, review-before-submit, upload path only from `upload-check`.
- Backup: SQLite online backup + files to a Google Drive for desktop folder.

## Consequences
All functional requirements kept. Unattended execution is limited to when the laptop is awake.
Portal logins, MFA and CAPTCHAs stay manual.
