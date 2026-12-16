# ADR 0002: Discovery sources, job inbox, resume truth rules

Date: 2026-12-16. Status: accepted (owner decisions on 2026-12-16).

## Discovery
Active checks every 2 hours remain primary. Order of preference per source: documented API,
then robots-permitted public pages/sitemaps, then alerts/manual. Implemented in `config/sources.toml`.
- Official APIs: 50 startup boards (Greenhouse, Lever, Ashby); ServiceNow via SmartRecruiters (ID to confirm).
- Low-rate checks of undocumented public search endpoints for Amazon, Apple, JPMorgan Chase and Oracle:
  approved by the owner. robots.txt checked per request; stop on 401/403/429/challenge.
- Sitemaps: Salesforce (Workday) and Walmart.
- Alerts + manual only: Microsoft, Google, Meta, Wellfound (no permitted automated method found);
  LinkedIn via pasted links plus alert emails.
- Unknown posting times are never ranked as fresh; first-seen time is shown beside them.

## Job inbox
Local IMAP with a Gmail app password in the OS credential store. Read-only (EXAMINE, BODY.PEEK).
Chosen over the Gmail connector (costs Claude usage per check) and the Gmail API (7-day token
expiry for unpublished personal apps).

## Resume truth rules (owner chose "Strict, but keep 5+ years")
Only verified profile facts and the five bank metrics. Extra skills only from a claimable list the
owner confirms. "5+ years" stays, pending the owner adding the experience that supports it; until then
the reviewer flags the claim for approval on each resume. PDF only.
