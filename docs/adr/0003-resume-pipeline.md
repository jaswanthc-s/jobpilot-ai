# ADR 0003: Resume pipeline

## Decision
- Claude writes a `ResumeSpec` (summary, 8 bullets per role each citing profile fact ids, 4–5 skill rows).
  Name, contact, employers, titles, dates, project and education always come from the master profile.
- Python checks it without AI: cited ids exist and belong to the role; every number appears in the cited facts;
  every known tool appears in the cited or same-role facts or in skills you confirmed as claimable; era dates
  (e.g. no LangGraph at a role that ended 12/2023); years claim vs dated experience; no AI-sounding phrases;
  no money / team-size claims; skills only from the profile; no duplicates.
- ReportLab draws the base layout (Carlito, metric-compatible with Calibri, bundled under the OFL). Spacing
  stretches or tightens within fixed limits; if the page cannot be full or cannot fit, nothing is rendered and the
  wording is fixed instead. Orphans (last line of 1–2 words) and skill rows wider than one line fail.
  The PDF is reopened with pypdf to confirm one page and that all text is present. Output is byte-reproducible.
- The `resume-reviewer` subagent reads each bullet against its cited facts and scores 0–100. Python decides:
  approve at 85+ with no critical issue or unsupported bullet; revise (max 2); otherwise hold for you.
- Approval pins a byte-identical copy named `<FirstName>_<Company>.pdf`; `upload-check` returns only that file
  after verifying its SHA-256.

## Why
Model judgement alone cannot guarantee truth or layout. Mechanical rules catch new numbers, tools and era
mistakes cheaply; the reviewer handles meaning. Python never calls Claude, so no API cost.
