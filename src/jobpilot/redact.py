"""Remove personal data and secrets from text before it reaches a log."""
from __future__ import annotations

import logging
import re

_PATTERNS = [
    (re.compile(r"[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}"), "[EMAIL]"),
    (re.compile(r"\b\d{3}-\d{2}-\d{4}\b"), "[SSN]"),
    (re.compile(r"(?<!\d)(?:\+?1[\s.-]?)?\(?\d{3}\)?[\s.-]?\d{3}[\s.-]?\d{4}(?!\d)"), "[PHONE]"),
    (re.compile(r"(?i)\b(password|passwd|pwd|otp|code|token|secret|api[_-]?key|cookie|session)\b(\s*[:=]\s*)\S+"),
     r"\1\2[REDACTED]"),
    (re.compile(r"(?i)\bbearer\s+[A-Za-z0-9._~+/-]+=*"), "Bearer [REDACTED]"),
    (re.compile(r"\b(?:sk|ghp|gho|xox[abp])[-_][A-Za-z0-9_-]{10,}\b"), "[TOKEN]"),
    (re.compile(r"\b\d{6}\b(?=.*\b(verification|code|otp)\b)", re.I), "[CODE]"),
]


def redact(text: str, extra_values: list[str] | None = None) -> str:
    if not text:
        return text
    for value in sorted(filter(None, extra_values or []), key=len, reverse=True):
        if len(value) >= 4:
            text = re.sub(re.escape(value), "[PRIVATE]", text, flags=re.I)
    for pat, repl in _PATTERNS:
        text = pat.sub(repl, text)
    return text


class RedactingFilter(logging.Filter):
    def __init__(self, extra_values: list[str] | None = None):
        super().__init__()
        self.extra_values = extra_values or []

    def filter(self, record: logging.LogRecord) -> bool:
        record.msg = redact(record.getMessage(), self.extra_values)
        record.args = ()
        return True
