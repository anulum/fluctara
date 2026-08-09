# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Operational Observability Contracts
"""Privacy-minimised operational signals, alerts, dashboards and reconciliation."""

from __future__ import annotations

from datetime import UTC, datetime
from enum import StrEnum
from typing import Annotated

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

Digest = Annotated[str, Field(pattern=r"^[0-9a-f]{64}$")]
SafeKey = Annotated[str, Field(pattern=r"^[A-Za-z0-9][A-Za-z0-9._:-]{0,127}$")]


def _aware(value: datetime, name: str) -> datetime:
    if value.tzinfo is None or value.utcoffset() is None:
        raise ValueError(f"{name} must include a UTC offset")
    return value.astimezone(UTC)


class OperationsModel(BaseModel):
    """Closed immutable base for operational control-plane records."""

    model_config = ConfigDict(extra="forbid", frozen=True)


class OperationalDomain(StrEnum):
    """Bounded low-cardinality operational ownership domains."""

    COMPILER = "compiler"
    DELIVERY = "delivery"
    DEVICE_QUALITY = "device_quality"
    COMMERCE = "commerce"
    ENTITLEMENT = "entitlement"
    DOWNLOAD = "download"
    EVIDENCE = "evidence"
    CORRECTION = "correction"
    SAFETY = "safety"
    QUEUE = "queue"
    WEBHOOK = "webhook"
    DRIFT = "drift"


class OperationalSignal(StrEnum):
    """Controlled signal vocabulary; arbitrary log messages are forbidden."""

    COMPLETED = "completed"
    FAILED = "failed"
    LAG = "lag"
    CORRECTED = "corrected"
    SAFETY_STOP = "safety_stop"
    BACKLOG = "backlog"
    DRIFT = "drift"
    QUALITY = "quality"


class OperationalSeverity(StrEnum):
    """Incident impact classification."""

    INFO = "info"
    WARNING = "warning"
    CRITICAL = "critical"


class OperationalOutcome(StrEnum):
    """Bounded outcome vocabulary."""

    OK = "ok"
    DEGRADED = "degraded"
    FAILED = "failed"
    STOPPED = "stopped"


class OperationalUnit(StrEnum):
    """Permitted aggregate units."""

    COUNT = "count"
    MILLISECONDS = "milliseconds"
    RATIO = "ratio"
    BYTES = "bytes"


class AlertState(StrEnum):
    """Durable incident lifecycle."""

    OPEN = "open"
    RESOLVED = "resolved"


class PageState(StrEnum):
    """Local page-outbox lifecycle; external delivery is owner-gated."""

    PENDING = "pending"
    ACKNOWLEDGED = "acknowledged"


class OperationalObservationCreate(OperationsModel):
    """Record one digest-correlated signal without raw identities or payloads."""

    idempotency_key: SafeKey
    domain: OperationalDomain
    signal: OperationalSignal
    severity: OperationalSeverity
    outcome: OperationalOutcome
    correlation_sha256: Digest
    trace_sha256: Digest | None = None
    value: float | None = Field(default=None, ge=0, le=1_000_000_000_000)
    unit: OperationalUnit | None = None
    occurred_at: datetime

    @field_validator("occurred_at")
    @classmethod
    def aware_occurred_at(cls, value: datetime) -> datetime:
        """Normalise the operational event clock to UTC."""

        return _aware(value, "occurred_at")

    @model_validator(mode="after")
    def value_has_unit(self) -> OperationalObservationCreate:
        """Keep numeric aggregates typed and prevent empty unit labels."""

        if (self.value is None) != (self.unit is None):
            raise ValueError("value and unit must be supplied together")
        return self


class OperationalObservation(OperationalObservationCreate):
    """Persisted operational signal projection."""

    event_id: SafeKey
    alert_id: SafeKey | None = None
    recorded_at: datetime
    expires_at: datetime

    @field_validator("recorded_at", "expires_at")
    @classmethod
    def aware_times(cls, value: datetime, info: object) -> datetime:
        """Normalise persistence timestamps to UTC."""

        return _aware(value, getattr(info, "field_name", "timestamp"))


class OperationalAlert(OperationsModel):
    """Deduplicated open or resolved incident without source identity."""

    alert_id: SafeKey
    domain: OperationalDomain
    signal: OperationalSignal
    severity: OperationalSeverity
    state: AlertState
    occurrence_count: int = Field(ge=1)
    page_state: PageState
    first_seen_at: datetime
    last_seen_at: datetime
    resolved_at: datetime | None = None

    @field_validator("first_seen_at", "last_seen_at", "resolved_at")
    @classmethod
    def aware_times(cls, value: datetime | None, info: object) -> datetime | None:
        """Normalise alert lifecycle timestamps to UTC."""

        return None if value is None else _aware(value, getattr(info, "field_name", "timestamp"))


class AlertResolution(OperationsModel):
    """Resolve one incident idempotently."""

    resolved_at: datetime

    @field_validator("resolved_at")
    @classmethod
    def aware_resolved_at(cls, value: datetime) -> datetime:
        """Require an absolute resolution time."""

        return _aware(value, "resolved_at")


class ProjectionFact(OperationsModel):
    """Digest-only authoritative fact supplied by a trusted reconciler."""

    domain: OperationalDomain
    projection_key_sha256: Digest
    state_sha256: Digest
    observed_count: int = Field(ge=0, le=2_147_483_647)
    observed_at: datetime

    @field_validator("observed_at")
    @classmethod
    def aware_observed_at(cls, value: datetime) -> datetime:
        """Require an absolute source observation time."""

        return _aware(value, "observed_at")


class ReconciliationRequest(OperationsModel):
    """Replace complete domain projections from bounded authoritative facts."""

    idempotency_key: SafeKey
    replace_domains: tuple[OperationalDomain, ...] = Field(min_length=1, max_length=12)
    facts: tuple[ProjectionFact, ...] = Field(max_length=500)

    @model_validator(mode="after")
    def facts_match_domains(self) -> ReconciliationRequest:
        """Reject partial facts outside the explicitly replaced domains."""

        domains = set(self.replace_domains)
        if len(domains) != len(self.replace_domains):
            raise ValueError("replace_domains must be unique")
        if any(fact.domain not in domains for fact in self.facts):
            raise ValueError("every fact domain must appear in replace_domains")
        identities = {(fact.domain, fact.projection_key_sha256) for fact in self.facts}
        if len(identities) != len(self.facts):
            raise ValueError("projection facts must have unique domain/key identities")
        return self


class ReconciliationResult(OperationsModel):
    """Idempotent repair counts for one complete snapshot."""

    run_id: SafeKey
    repaired: int = Field(ge=0)
    removed: int = Field(ge=0)
    unchanged: int = Field(ge=0)
    completed_at: datetime

    @field_validator("completed_at")
    @classmethod
    def aware_completed_at(cls, value: datetime) -> datetime:
        """Require an absolute reconciliation completion time."""

        return _aware(value, "completed_at")


class RetentionRequest(OperationsModel):
    """Purge one bounded observation batch before an owner-selected cutoff."""

    cutoff: datetime
    limit: int = Field(default=1000, ge=1, le=10_000)

    @field_validator("cutoff")
    @classmethod
    def aware_cutoff(cls, value: datetime) -> datetime:
        """Require an absolute retention cutoff."""

        return _aware(value, "cutoff")


class RetentionResult(OperationsModel):
    """Count removed by one bounded retention pass."""

    removed: int = Field(ge=0)


class DomainDashboard(OperationsModel):
    """Durable aggregate for one bounded operational domain."""

    domain: OperationalDomain
    observations: int = Field(ge=0)
    failures: int = Field(ge=0)
    open_alerts: int = Field(ge=0)
    pending_pages: int = Field(ge=0)
    projections: int = Field(ge=0)
    projected_count: int = Field(ge=0)
    last_observed_at: datetime | None = None

    @field_validator("last_observed_at")
    @classmethod
    def aware_last_observed_at(cls, value: datetime | None) -> datetime | None:
        """Normalise the optional latest event time."""

        return None if value is None else _aware(value, "last_observed_at")


class OperationsDashboard(OperationsModel):
    """Dashboard computed only from durable operational tables."""

    generated_at: datetime
    domains: tuple[DomainDashboard, ...]

    @field_validator("generated_at")
    @classmethod
    def aware_generated_at(cls, value: datetime) -> datetime:
        """Require an absolute dashboard generation time."""

        return _aware(value, "generated_at")
