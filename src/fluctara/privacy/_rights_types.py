# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Privacy rights contracts and journal value checks
"""Privacy rights contracts and journal value checks."""

from __future__ import annotations

import hashlib
import json
import re
from dataclasses import dataclass, field
from datetime import UTC, datetime
from enum import StrEnum
from typing import Any, Protocol, runtime_checkable

from fluctara.privacy.registry import (
    COMPONENT_BY_ID,
    PURPOSE_REGISTRY_VERSION,
)

RIGHTS_SCHEMA_VERSION = 4
RECEIPT_SCHEMA_VERSION = "fluctara.rights.receipt.v1"
_TERMINAL_COMPONENT_STATES = frozenset(
    {"completed", "retained", "delayed", "failed", "not_applicable"}
)
_SUCCESS_COMPONENT_STATES = frozenset({"completed", "retained", "delayed", "not_applicable"})
# A job is partial only when a component actually did its part; a component the operation
# does not apply to finished nothing, so with only failures beside it the job failed.
_PROGRESS_COMPONENT_STATES = _SUCCESS_COMPONENT_STATES - {"not_applicable"}
_SAFE_CODE = re.compile(r"^[a-z0-9][a-z0-9_.:-]{0,127}$")
_IDEMPOTENCY_KEY = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_.:-]{0,127}$")
_PROHIBITED_RECEIPT_KEYS = frozenset(
    {
        "email",
        "name",
        "full_name",
        "display_name",
        "subject_id",
        "user_id",
        "row",
        "value",
        "payload",
        "credential",
        "ip_address",
        "user_agent",
    }
)


def _utc_now() -> datetime:
    """Return the current wall-clock time in UTC; the store's default clock."""
    return datetime.now(UTC)


def _canonical_digest(value: object) -> str:
    """Return the SHA-256 of the key-sorted compact JSON encoding of ``value``."""
    encoded = json.dumps(value, sort_keys=True, separators=(",", ":"), default=str).encode()
    return hashlib.sha256(encoded).hexdigest()


def _require_component(component_id: str) -> None:
    """Reject a component identifier that the manifest does not declare."""
    if component_id not in COMPONENT_BY_ID:
        raise ValueError("unknown manifest component")


def _safe_code(value: str, field_name: str) -> str:
    """Normalise a controlled code or raise ``ValueError`` naming ``field_name``."""
    normalized = value.strip().lower()
    if not _SAFE_CODE.fullmatch(normalized):
        raise ValueError(f"{field_name} is not a controlled code")
    return normalized


class RightsOperation(StrEnum):
    """Enumerate supported privacy-rights operations."""

    ACCESS = "access"
    PORTABILITY = "portability"
    RECTIFICATION = "rectification"
    RESTRICTION = "restriction"
    OBJECTION = "objection"
    WITHDRAWAL = "withdrawal"
    ERASURE = "erasure"
    RETENTION = "retention"
    RESTORE_RECONCILIATION = "restore_reconciliation"


class JobStatus(StrEnum):
    """Lifecycle states of a durable privacy-rights job."""

    PENDING = "pending"
    RUNNING = "running"
    PARTIAL = "partial"
    COMPLETED = "completed"
    FAILED = "failed"
    CANCELLED = "cancelled"


class ComponentStatus(StrEnum):
    """Execution states of one component in a privacy-rights job."""

    PENDING = "pending"
    RUNNING = "running"
    COMPLETED = "completed"
    RETAINED = "retained"
    DELAYED = "delayed"
    FAILED = "failed"
    NOT_APPLICABLE = "not_applicable"


class GrantStatus(StrEnum):
    """Current state of one versioned purpose decision."""

    MISSING = "missing"
    GRANTED = "granted"
    WITHDRAWN = "withdrawn"
    EXPIRED = "expired"


class ArtifactRehydrationError(RuntimeError):
    """A completed read job cannot reproduce its digest-bound artifact."""


@dataclass(frozen=True)
class ProcessingDecision:
    """Value-free processing permission result."""

    allowed: bool
    reason: str
    purpose_id: str
    action: str
    registry_version: str = PURPOSE_REGISTRY_VERSION


@dataclass(frozen=True)
class AdapterResult:
    """One idempotent component result; artifact is never journalled."""

    status: ComponentStatus
    action_code: str
    record_count: int = 0
    artifact: Any | None = field(default=None, repr=False, compare=False)
    artifact_digest: str | None = None
    prior_artifact_digest: str | None = None
    exception_code: str | None = None
    retryable: bool = False
    next_review_at: str | None = None

    def __post_init__(self) -> None:
        """Reject results whose status, retry flag and codes contradict each other."""
        if self.record_count < 0:
            raise ValueError("record_count must be non-negative")
        _safe_code(self.action_code, "action_code")
        if self.exception_code is not None:
            _safe_code(self.exception_code, "exception_code")
        if self.status == ComponentStatus.FAILED and not self.exception_code:
            raise ValueError("failed adapter result requires exception_code")
        if self.status != ComponentStatus.FAILED and self.retryable:
            raise ValueError("only failed results may be retryable")


@runtime_checkable
class RightsAdapter(Protocol):
    """Bounded domain-store adapter used by the rights coordinator."""

    component_id: str
    manifest_version: str

    def process(
        self,
        operation: RightsOperation,
        subject_id: str,
        job_id: str,
    ) -> AdapterResult:
        """Apply one idempotent rights operation for one subject."""
        ...


@dataclass(frozen=True)
class RunOutcome:
    """Receipt plus ephemeral authenticated export artifacts."""

    receipt: dict[str, Any]
    artifacts: dict[str, Any]
