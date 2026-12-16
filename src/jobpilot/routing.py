"""Model and effort selection policy.

This module decides what to *request*. What actually ran is whatever Claude
Code reports, recorded separately in ai_tasks.model_reported.
"""
from __future__ import annotations

import tomllib
from dataclasses import dataclass
from pathlib import Path

# Failures that a stronger model cannot fix. These stop and open a blocker.
NON_ESCALATABLE = {
    "missing_credentials", "captcha", "mfa", "permission_denied", "network", "unknown_personal_info",
    "legal_question", "usage_limit", "site_blocked",
}


@dataclass(frozen=True)
class Choice:
    level: int
    model: str
    effort: str
    attempt: int
    action: str  # run | escalate | stop | deterministic


class Router:
    def __init__(self, config: dict):
        self.levels = {int(k): v for k, v in config["levels"].items()}
        self.tasks = config["tasks"]
        self.max_attempts = int(config.get("max_attempts", 3))
        self.max_level = max(self.levels)

    @classmethod
    def from_file(cls, path: str | Path) -> "Router":
        with open(path, "rb") as f:
            return cls(tomllib.load(f))

    def choose(self, task_type: str, *, attempt: int = 1, last_failure: str | None = None,
               high_risk: bool = False) -> Choice:
        if task_type not in self.tasks:
            raise KeyError(f"unknown task type {task_type!r}")
        base = int(self.tasks[task_type])
        if base == 0:
            return Choice(0, "none", "none", attempt, "deterministic")
        if high_risk:
            base = max(base, 4)
        if last_failure in NON_ESCALATABLE:
            return Choice(base, self.levels[base]["model"], self.levels[base]["effort"], attempt, "stop")
        if attempt > self.max_attempts:
            return Choice(base, self.levels[base]["model"], self.levels[base]["effort"], attempt, "stop")
        # attempt 1: base level; attempt 2: same level with targeted feedback; attempt 3+: one level up.
        level = min(base + max(0, attempt - 2), self.max_level)
        action = "run" if level == base else "escalate"
        return Choice(level, self.levels[level]["model"], self.levels[level]["effort"], attempt, action)
