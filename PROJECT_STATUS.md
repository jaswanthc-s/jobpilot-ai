# Project status

**Current phase:** 1 (foundation) done; Phase 2 next. Updated 2026-12-16.

## Completed
- Phase 0 architecture review; architecture approved by you on 2026-12-16 (see `docs/adr/0001-architecture.md`).
- SQLite schema v1: jobs, sources, events, analyses (cached by description hash), eligibility evidence,
  resume versions/evaluations, applications, screening questions, approved answers, portal accounts
  (no secret columns), verified workflows, source runs, blockers, backups, AI tasks, run locks.
- State machine for all 21 statuses with guards (approved resume required, evidence required to mark APPLIED
  or to leave SUBMISSION_UNCONFIRMED, optimistic concurrency).
- Duplicate-submission guard enforced in code and by a unique index.
- Resume integrity: per-job folders, SHA-256 at registration, `upload-check` before every upload,
  pinned `approved_resume.pdf`, write-once `submitted_resume.pdf`.
- Master profile schema (unknown work authorization blocks applying), fact ids for truth checks.
- Answer library with job > employer > global scopes and reconfirmation rules.
- Model routing policy with bounded escalation and non-escalatable failures.
- Log redaction, run lock with stale-lock takeover, DB snapshot backup with integrity check.
- Settings with safe defaults (dry run on, submission off).

## Test results
46 passed (pytest, Python 3.13, Linux) on 2026-12-16. Not yet run on your Windows ARM64 laptop.

## Verification levels
| Feature | Status |
| --- | --- |
| Storage, states, guards, answers, routing, backup | Verified by automated tests (not yet on device) |
| Discovery, filtering, dedup, ranking | Not implemented (Phase 2) |
| Resume pipeline | Not implemented (Phase 3) |
| Applications, Gmail, scheduling | Not implemented |

## Blockers needing your input
See questions G1–G6 in the review doc (template format, plan tier, job inbox, big-ten discovery,
startup list, code location).

## Next step
Phase 2: manual intake (LinkedIn link + pasted text), one Greenhouse/Lever/Ashby source, hard filters,
dedup, tiered ranking, minimal FastAPI dashboard with Input Center.

## Known limitations
- Unattended runs only while the laptop is awake and the Claude desktop app is open.
- Big-tech portals will need you for logins, MFA and CAPTCHAs.
