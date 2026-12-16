"""Job lifecycle states and the only allowed transitions between them.

Every status change goes through ``jobpilot.store.transition`` which checks
this table, applies the guards below and writes an event row in one
transaction.
"""
from __future__ import annotations

from enum import StrEnum


class Status(StrEnum):
    DISCOVERED = "DISCOVERED"
    FILTERED_OUT = "FILTERED_OUT"
    QUALIFIED = "QUALIFIED"
    ANALYZED = "ANALYZED"
    RESUME_GENERATED = "RESUME_GENERATED"
    RESUME_REVISION_REQUIRED = "RESUME_REVISION_REQUIRED"
    RESUME_APPROVED = "RESUME_APPROVED"
    ELIGIBILITY_REVIEW = "ELIGIBILITY_REVIEW"
    READY_TO_APPLY = "READY_TO_APPLY"
    APPLYING = "APPLYING"
    NEEDS_INPUT = "NEEDS_INPUT"
    NEEDS_VERIFICATION = "NEEDS_VERIFICATION"
    NEEDS_APPROVAL = "NEEDS_APPROVAL"
    SUBMISSION_UNCONFIRMED = "SUBMISSION_UNCONFIRMED"
    APPLIED = "APPLIED"
    FAILED = "FAILED"
    BLOCKED = "BLOCKED"
    SKIPPED = "SKIPPED"
    INTERVIEW = "INTERVIEW"
    OFFER = "OFFER"
    REJECTED = "REJECTED"


S = Status

TRANSITIONS: dict[Status, frozenset[Status]] = {
    S.DISCOVERED: frozenset({S.QUALIFIED, S.FILTERED_OUT, S.SKIPPED, S.FAILED}),
    # A filtered job can be brought back by you (manual override).
    S.FILTERED_OUT: frozenset({S.QUALIFIED}),
    S.QUALIFIED: frozenset({S.ANALYZED, S.FILTERED_OUT, S.SKIPPED, S.FAILED}),
    S.ANALYZED: frozenset({S.RESUME_GENERATED, S.FILTERED_OUT, S.SKIPPED, S.FAILED}),
    S.RESUME_GENERATED: frozenset({
        S.RESUME_APPROVED, S.RESUME_REVISION_REQUIRED, S.NEEDS_APPROVAL, S.FAILED, S.SKIPPED,
    }),
    S.RESUME_REVISION_REQUIRED: frozenset({S.RESUME_GENERATED, S.NEEDS_APPROVAL, S.SKIPPED, S.FAILED}),
    S.RESUME_APPROVED: frozenset({S.ELIGIBILITY_REVIEW, S.READY_TO_APPLY, S.SKIPPED}),
    S.ELIGIBILITY_REVIEW: frozenset({S.READY_TO_APPLY, S.FILTERED_OUT, S.SKIPPED}),
    S.READY_TO_APPLY: frozenset({S.APPLYING, S.BLOCKED, S.SKIPPED, S.ELIGIBILITY_REVIEW}),
    S.APPLYING: frozenset({
        S.NEEDS_INPUT, S.NEEDS_VERIFICATION, S.NEEDS_APPROVAL, S.SUBMISSION_UNCONFIRMED,
        S.APPLIED, S.FAILED, S.BLOCKED,
    }),
    S.NEEDS_INPUT: frozenset({S.APPLYING, S.READY_TO_APPLY, S.BLOCKED, S.SKIPPED}),
    S.NEEDS_VERIFICATION: frozenset({S.APPLYING, S.READY_TO_APPLY, S.BLOCKED, S.SKIPPED}),
    S.NEEDS_APPROVAL: frozenset({
        S.APPLYING, S.READY_TO_APPLY, S.RESUME_APPROVED, S.RESUME_REVISION_REQUIRED, S.SKIPPED,
    }),
    # Only leave this state with evidence either way (see guards).
    S.SUBMISSION_UNCONFIRMED: frozenset({S.APPLIED, S.READY_TO_APPLY, S.BLOCKED}),
    S.APPLIED: frozenset({S.INTERVIEW, S.REJECTED, S.OFFER}),
    S.INTERVIEW: frozenset({S.OFFER, S.REJECTED}),
    S.FAILED: frozenset({S.QUALIFIED, S.ANALYZED, S.READY_TO_APPLY, S.SKIPPED}),
    S.BLOCKED: frozenset({S.READY_TO_APPLY, S.NEEDS_INPUT, S.SKIPPED}),
    S.SKIPPED: frozenset({S.QUALIFIED}),
    S.OFFER: frozenset(),
    S.REJECTED: frozenset(),
}

# States in which a submission may already have happened or be in progress.
# A second application for the same job is refused while any of these hold.
SUBMISSION_STATES = frozenset({S.APPLYING, S.SUBMISSION_UNCONFIRMED, S.APPLIED, S.INTERVIEW, S.OFFER})

# Leaving these needs a written reason (evidence) on the event.
EVIDENCE_REQUIRED = {
    (S.APPLYING, S.APPLIED),
    (S.SUBMISSION_UNCONFIRMED, S.APPLIED),
    (S.SUBMISSION_UNCONFIRMED, S.READY_TO_APPLY),
    (S.FILTERED_OUT, S.QUALIFIED),
}


class TransitionError(ValueError):
    pass


def check_transition(current: Status, target: Status, evidence: str | None = None) -> None:
    current, target = Status(current), Status(target)
    if target not in TRANSITIONS[current]:
        raise TransitionError(f"{current} -> {target} is not an allowed transition")
    if (current, target) in EVIDENCE_REQUIRED and not (evidence and evidence.strip()):
        raise TransitionError(f"{current} -> {target} requires evidence")
