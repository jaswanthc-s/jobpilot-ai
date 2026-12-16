# Project status

**Current phase:** 2 (discovery) in progress. Updated 2026-12-16.

## Completed
- Phase 0 review and Phase 1 foundation (see ADR 0001).
- Discovery engine (no AI): polite HTTP client with robots.txt checks and stop-on-block; adapters for
  Greenhouse, Lever, Ashby, SmartRecruiters, Amazon, Oracle HCM; source registry with 50 verified startup boards.
- Deterministic filters with quoted evidence: US citizenship / green card only / H-1B only / clearance / ITAR /
  OPT excluded, 6+ required years (preferred years ignored), excluded titles, non-engineering roles, outside US.
- Cross-source dedup (source ID, requisition, canonical URL, company+title+location with text similarity).
- Tiered ranking with explanations; unknown posting time and unknown applicant counts never rank as good values.
- LinkedIn manual intake (job ID from link + pasted description); your two searches available as links.
- Read-only Gmail IMAP reader with classification (confirmation, verification, interview, rejection, alert).
- CLI: discover, sources, queue, add-linkedin, linkedin-searches, email setup/test.
- Draft master profile from your base resume (private, not in code).

## Test results
114 passed (pytest) on 2026-12-16 in the cloud. Live run against all 50 startup boards: 50/50 sources OK.
Not yet run on your Windows ARM64 laptop.

## Verification levels
| Feature | Status |
| --- | --- |
| Storage, states, guards, answers, routing, backup | Verified by tests |
| Startup board discovery (50 sources) | Verified live (cloud) |
| Filters, dedup, ranking, LinkedIn intake | Verified by tests + live sample |
| Amazon, JPMorgan Chase, Oracle adapters | Implemented, not yet verified live (hosts not reachable from the cloud) |
| Apple, Salesforce/Walmart sitemaps, Y Combinator | Not implemented yet |
| Email reader | Verified with a fake mail server; needs your app password for a live test |
| Resume pipeline, applying, dashboard, scheduling | Not implemented |

## Blockers needing your input
- Experience supporting "5+ years" (role, employer, dates, facts).
- Work authorization details for the profile.
- Job-search email address and app password (setup steps in the sources doc).

## Next step
Remaining source adapters (Salesforce, Walmart, YC, Apple), first run on your laptop, then the dashboard
and the resume pipeline (ReportLab template matching your base resume).

## Known limitations
- Unattended runs only while the laptop is awake.
- Microsoft, Google, Meta, Wellfound rely on alerts and manual intake.
- JPMorgan Chase jobs are flagged for your review (current employer).
