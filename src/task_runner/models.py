"""Shared data models for command and evaluation results."""

from __future__ import annotations

from dataclasses import asdict, dataclass
from enum import Enum
from typing import Any, Dict, Optional


class CommandStatus(str, Enum):
    RUNNING = "running"
    SUCCEEDED = "succeeded"
    FAILED = "failed"


class TestOutcome(str, Enum):
    PASS = "pass"
    ASSERTION_FAILURE = "assertion_failure"
    SKIPPED = "skipped"
    NOT_COLLECTED = "not_collected"
    COLLECTION_ERROR = "collection_error"
    SETUP_ERROR = "setup_error"
    TIMEOUT = "timeout"
    INFRASTRUCTURE_ERROR = "infrastructure_error"


@dataclass(frozen=True)
class TestResult:
    phase: str
    bucket: str
    selector: str
    outcome: TestOutcome
    duration_ms: int
    exit_code: Optional[int]
    detail: str = ""

    def to_dict(self) -> Dict[str, Any]:
        value = asdict(self)
        value["outcome"] = self.outcome.value
        return value

