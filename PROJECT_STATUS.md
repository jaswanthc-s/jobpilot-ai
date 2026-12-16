# Project status

**Current phase:** 4 (assisted applying + schedule) built; first application recorded. Updated 2026-12-16.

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
- Local dashboard (`jobpilot dashboard`, localhost only): overview tiles, source health, Run now, ranked job queue
  with search by job ID / requisition / company / role, job detail (description, evidence, resumes, applications,
  history), Input Center for blockers and profile gaps, Add LinkedIn job form, pause / dry run / submission switches.
- Installed on your laptop (Windows 11 ARM64, native Python 3.13): all tests pass; live run found 124 jobs
  (Amazon 112, OpenAI 10, Anthropic 2). JPMorgan Chase's robots.txt blocks its job API, so it moved to alerts/manual.
- Resume pipeline (ADR 0003): ReportLab template matching the base resume (Carlito = Calibri metrics, Letter,
  one full page); `tailor-resume` Skill from your prompt; `job-analyst` and `resume-reviewer` subagents;
  deterministic truth checks (fact citations, numbers, tools per role, era dates, claimable skills, years claim,
  AI-sounding phrases) and layout checks (one page, fill, orphans, one-line skill rows, PDF text round trip);
  approve / revise (max 2) / hold; approved copy pinned as `Jaswanth_<Company>.pdf` and returned by upload-check.
- Phase 4: `apply-job` Skill (Claude in Chrome fills, you submit), application lifecycle commands, saved-answer
  lookup, Input Center questions; inbox matcher (confirmation emails mark unconfirmed submissions APPLIED;
  interviews and rejections become Input Center items); `scheduled-run` + Task Scheduler script for every 2 hours;
  `record-applied` for applications you submit by hand; resume PDFs open from the dashboard.
- Laptop filler `jobpilot fill` (Playwright + Edge): fills Ashby/Greenhouse/Lever-style forms from the profile,
  approved saved answers and owner-approved `form_answers.json`; attaches the verified resume; never clicks Submit;
  records APPLIED from the confirmation page. Field scanner checked read-only against the live Cohere Ashby form.
- `resume ready` / dashboard "Ready to upload": `data\upload\` holds only the staged job's verified PDF.
- First real run: Databricks Forward Deployed Engineer (Dallas listed). v1 revised for one stretched verb, v2 approved (87).

## Test results
139 passed (pytest) on 2026-12-16 in the cloud; 114/114 on your laptop before the dashboard was added.
Live run against all 50 startup boards: 50/50 sources OK.

## Verification levels
| Feature | Status |
| --- | --- |
| Storage, states, guards, answers, routing, backup | Verified by tests |
| Startup board discovery (50 sources) | Verified live (cloud) |
| Filters, dedup, ranking, LinkedIn intake | Verified by tests + live sample |
| Amazon adapter | Verified live on your laptop |
| JPMorgan Chase | Blocked by its robots.txt; alerts and manual intake |
| Oracle adapter | Implemented, disabled until its site number is confirmed |
| Apple, Salesforce/Walmart sitemaps, Y Combinator | Not implemented yet |
| Email reader | Verified with a fake mail server; needs your app password for a live test |
| Dashboard | Verified by tests (cloud) |
| Resume pipeline | Verified by tests + one real job (cloud) |
| Assisted applying | Databricks applied by hand; Cohere form filled via Claude in Chrome |
| Laptop filler (`jobpilot fill`) | Tested on Ashby/Greenhouse/Lever-shaped pages; first live run on laptop pending |
| 2-hour schedule | Script ready; install on laptop pending |
| Inbox matching | Verified by tests; live after schedule install |

## Blockers needing your input
- Claimable skills (tools you can discuss in an interview that are not in a fact), e.g. Java, BigQuery.
- Whether to add "35% to 78% weekly adoption" as a JP Morgan Chase fact.
- Education dates; LinkedIn / GitHub / portfolio links.

## Next step
Install the schedule, first assisted application, then remaining source adapters (Salesforce, Walmart, YC, Apple),
alert-email intake (Microsoft, Google, Meta, Wellfound, LinkedIn alerts) and Drive backup.

## Known limitations
- Unattended runs only while the laptop is awake.
- Microsoft, Google, Meta, Wellfound rely on alerts and manual intake.
- JPMorgan Chase jobs are flagged for your review (current employer).
