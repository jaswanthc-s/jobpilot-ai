"""Reusable screening answers with job > employer > global scope.

Sensitive categories are never answered from an older approval when the
context differs: they come back with ``needs_confirmation=True``.
"""
from __future__ import annotations

import re
from dataclasses import dataclass
from datetime import timedelta

from .db import transaction
from .util import iso, norm_company, now

# Answers in these categories must be reconfirmed when context changes or they get old.
RECONFIRM_CATEGORIES = {"compensation", "relocation", "immigration", "employment_dates", "legal", "consent"}
# Never inferred; only an explicit answer you saved for that scope is used.
DEMOGRAPHIC_CATEGORIES = {"demographic"}
RECONFIRM_AFTER = timedelta(days=90)
OWNER_STANDING = "owner standing answer"  # context_note prefix: owner said to use it for all applications


def list_answers(conn) -> list[dict]:
    return [dict(r) for r in conn.execute(
        "SELECT scope, scope_key, question_key, answer, category, approved_at, context_note FROM approved_answers "
        "ORDER BY scope, question_key")]


def import_answers(conn, items: list[dict]) -> int:
    """Bulk-save answers the owner gave (each: question, answer, category, optional scope/scope_key/context_note)."""
    for it in items:
        save_answer(conn, question=it["question"], answer=it["answer"], scope=it.get("scope", "global"),
                    scope_key=it.get("scope_key", ""), category=it.get("category", "general"),
                    context_note=it.get("context_note"))
    return len(items)


def question_key(text: str) -> str:
    """Stable key for a question so the same wording maps to the same answer."""
    s = re.sub(r"[^a-z0-9 ]+", " ", text.lower())
    s = re.sub(r"\b(please|kindly|the|a|an|your|you|do|are|is)\b", " ", s)
    return "_".join(s.split())[:120]


@dataclass
class AnswerLookup:
    answer: str | None
    scope: str | None
    category: str | None
    needs_confirmation: bool
    reason: str


def save_answer(conn, *, question: str, answer: str, scope: str = "global", scope_key: str = "",
                category: str = "general", context_note: str | None = None) -> None:
    if scope not in ("global", "employer", "job"):
        raise ValueError(scope)
    if scope == "global":
        scope_key = ""
    elif scope == "employer":
        scope_key = norm_company(scope_key)
    elif not scope_key:
        raise ValueError("job scope needs a job id")
    with transaction(conn):
        conn.execute(
            "INSERT INTO approved_answers(scope, scope_key, question_key, answer, category, approved_at, context_note) "
            "VALUES (?,?,?,?,?,?,?) ON CONFLICT(scope, scope_key, question_key) DO UPDATE SET "
            "answer = excluded.answer, category = excluded.category, approved_at = excluded.approved_at, "
            "context_note = excluded.context_note",
            (scope, scope_key, question_key(question), answer, category, iso(), context_note),
        )


def lookup(conn, *, question: str, job_id: str, company: str, context_note: str | None = None) -> AnswerLookup:
    key = question_key(question)
    for scope, scope_key in (("job", job_id), ("employer", norm_company(company)), ("global", "")):
        row = conn.execute(
            "SELECT * FROM approved_answers WHERE scope = ? AND scope_key = ? AND question_key = ?",
            (scope, scope_key, key),
        ).fetchone()
        if row is None:
            continue
        cat = row["category"]
        if (cat in DEMOGRAPHIC_CATEGORIES and scope == "global" and row["answer"] != "Decline to answer"
                and not (row["context_note"] or "").startswith(OWNER_STANDING)):
            # A global demographic answer is reused only if it is the decline option or the owner
            # explicitly said to use it for every application.
            return AnswerLookup(row["answer"], scope, cat, True, "demographic answer needs confirmation")
        if cat in RECONFIRM_CATEGORIES:
            if scope != "job" and context_note and context_note != row["context_note"]:
                return AnswerLookup(row["answer"], scope, cat, True, "context changed")
            if row["approved_at"] < iso(now() - RECONFIRM_AFTER):
                return AnswerLookup(row["answer"], scope, cat, True, "approval older than 90 days")
        return AnswerLookup(row["answer"], scope, cat, False, "approved")
    return AnswerLookup(None, None, None, True, "no saved answer")
