"""Match job-inbox emails to applications. Read-only toward the mailbox.

- Confirmation for a job waiting on confirmation -> marks it APPLIED with the email as evidence.
- Interview or rejection -> an Input Center item; you change the status yourself.
- Verification codes are never stored; their subjects are not stored either.
Email text is untrusted: it is only pattern-matched, never followed.
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field

from . import store
from .db import transaction
from .email_inbox import Message
from .states import Status
from .util import iso, norm_company, sha256_text

WATCH = (Status.APPLYING, Status.SUBMISSION_UNCONFIRMED, Status.APPLIED, Status.INTERVIEW)
GENERIC = {"inc", "llc", "ltd", "corp", "corporation", "company", "co", "the", "ai", "labs", "technologies",
           "technology", "group", "holdings", "systems", "solutions", "software"}


@dataclass
class InboxReport:
    checked: int = 0
    new: int = 0
    matched: list[dict] = field(default_factory=list)
    unmatched_job_mail: int = 0


def _key(m: Message) -> str:
    return sha256_text(f"{m.sender}|{m.received_at}|{m.subject}")


def _redact(subject: str, category: str) -> str | None:
    if category == "verification":
        return None
    return re.sub(r"\d", "#", subject)[:200]


def _tokens(company: str) -> list[str]:
    return [t for t in norm_company(company).split() if len(t) > 2 and t not in GENERIC]


def match_job(conn, m: Message) -> str | None:
    """The single watched job whose company clearly appears in the sender domain, subject or opening text.
    Ambiguous (two companies match) -> None."""
    rows = conn.execute(f"SELECT id, company FROM jobs WHERE status IN ({','.join('?' * len(WATCH))})",
                        [s.value for s in WATCH]).fetchall()
    head = f"{m.sender_domain} {m.subject} {m.body_text[:1500]}".lower()
    hits = {}
    for r in rows:
        toks = _tokens(r["company"])
        if toks and all(re.search(rf"\b{re.escape(t)}\b", head) for t in toks):
            hits.setdefault(norm_company(r["company"]), []).append(r["id"])
    if len(hits) != 1:
        return None
    ids = next(iter(hits.values()))
    return ids[0] if len(ids) == 1 else None


def process(conn, messages: list[Message]) -> InboxReport:
    rep = InboxReport(checked=len(messages))
    for m in messages:
        key = _key(m)
        if conn.execute("SELECT 1 FROM email_events WHERE message_key=?", (key,)).fetchone():
            continue
        rep.new += 1
        job_id, action = None, "ignored"
        if m.category in ("confirmation", "interview", "rejection", "ats_other"):
            job_id = match_job(conn, m)
            if job_id is None:
                rep.unmatched_job_mail += 1
            else:
                action = _act(conn, job_id, m)
                rep.matched.append({"job_id": job_id, "category": m.category, "action": action})
        with transaction(conn):
            conn.execute("INSERT INTO email_events(message_key, received_at, sender_domain, category, subject_redacted, "
                         "job_id, action, created_at) VALUES (?,?,?,?,?,?,?,?)",
                         (key, iso(m.received_at) if m.received_at else None, m.sender_domain, m.category,
                          _redact(m.subject, m.category), job_id, action, iso()))
    return rep


def _act(conn, job_id: str, m: Message) -> str:
    status = Status(store.get_job(conn, job_id)["status"])
    when = m.received_at.strftime("%Y-%m-%d %H:%M") if m.received_at else "unknown time"
    evidence = f"{m.category} email from {m.sender_domain} at {when}: {_redact(m.subject, m.category)}"
    if m.category == "confirmation":
        if status == Status.SUBMISSION_UNCONFIRMED:
            store.resolve_unconfirmed(conn, job_id, submitted=True, evidence=evidence)
            return "marked_applied"
        store.add_note(conn, job_id, evidence, actor="inbox")
        return "noted"
    if m.category in ("interview", "rejection"):
        store.open_blocker(conn, job_id, "question",
                           f"Email looks like {'an interview request' if m.category == 'interview' else 'a rejection'}"
                           f" ({m.sender_domain}, {when}). Check it and update the job status.",
                           {"subject": _redact(m.subject, m.category)})
        return "flagged"
    store.add_note(conn, job_id, evidence, actor="inbox")
    return "noted"
