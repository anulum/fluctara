# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Timing Truth Qualification Contracts
"""Closed contracts for setup-specific end-to-end timing evidence."""

from __future__ import annotations

import hashlib
import json
from collections.abc import Mapping
from datetime import UTC, datetime
from enum import StrEnum
from typing import Annotated, Literal, cast

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from fluctara.contracts.frames import TimeOrigin, TimePoint

TIMING_QUALIFICATION_SCHEMA_V1 = "fluctara.timing-qualification.v1"
MAX_WIRE_INTEGER = 9_007_199_254_740_991

#: Canonical qualification kind for user-attested acoustic round-trip upper bounds.
LOOPBACK_ROUND_TRIP_UPPER_BOUND: Literal["loopback_round_trip_upper_bound"] = (
    "loopback_round_trip_upper_bound"
)
#: Prespecified timing budget identifier for acoustic loopback upper-bound checks.
LOOPBACK_ROUND_TRIP_UPPER_BOUND_BUDGET_ID = "loopback-round-trip-upper-bound.v1"
#: Measure-qualification identifier for acoustic loopback upper-bound checks.
LOOPBACK_ROUND_TRIP_UPPER_BOUND_MEASURE_ID = "audio.loopback.round-trip-upper-bound"
#: Conservative round-trip latency ceiling (ms) guaranteeing one-way output latency < 40 ms.
LOOPBACK_TIER1_MAX_ROUND_TRIP_MS = 40.0
#: Minimum acceptable peak-to-sidelobe ratio (dB) required to trust a correlation peak.
LOOPBACK_MIN_PSLR_DB = 18.0
#: Maximum acceptable multi-run standard deviation (ms) across probe repeats.
LOOPBACK_MAX_JITTER_MS = 5.0
#: Strict nanosecond ceiling (< 40 ms) enforced on the loopback actuator stage.
LOOPBACK_MAX_LATENCY_NS = 39_999_999
#: Strict nanosecond uncertainty ceiling (<= 5 ms jitter) enforced on the loopback actuator stage.
LOOPBACK_MAX_UNCERTAINTY_NS = 5_000_000
LOOPBACK_ALIGNMENT_UNCERTAINTY_SAMPLES = 2.0


def loopback_alignment_uncertainty_ms(sample_rate_hz: int) -> float:
    """Return conservative alignment and sub-sample interpolation uncertainty in milliseconds."""
    return (LOOPBACK_ALIGNMENT_UNCERTAINTY_SAMPLES * 1000.0) / float(max(1, sample_rate_hz))


Identifier = Annotated[
    str,
    Field(min_length=1, max_length=128, pattern=r"^[a-z0-9][a-z0-9._:/+-]*$"),
]
Label = Annotated[
    str,
    Field(min_length=1, max_length=512, pattern=r"^[^\x00-\x1f\x7f-\x9f]+$"),
]
Digest = Annotated[str, Field(pattern=r"^[0-9a-f]{64}$")]
WireInteger = Annotated[int, Field(ge=0, le=MAX_WIRE_INTEGER)]
PositiveWireInteger = Annotated[int, Field(ge=1, le=MAX_WIRE_INTEGER)]
SignedWireInteger = Annotated[
    int,
    Field(ge=-(2**53 - 1), le=2**53 - 1),
]
Ratio = Annotated[float, Field(ge=0.0, le=1.0, allow_inf_nan=False)]


class FrozenModel(BaseModel):
    """Closed immutable timing-qualification value."""

    model_config = ConfigDict(extra="forbid", frozen=True, populate_by_name=True)


class TimingStage(StrEnum):
    """Ordered boundaries from sensor observation to delivery receipt."""

    SENSOR_TO_FRAME = "sensor_to_frame"
    CLOCK_CORRECTION = "clock_correction"
    CONTROLLER = "controller"
    PROTOCOL_COMPILE = "protocol_compile"
    SCHEDULER = "scheduler"
    ACTUATOR = "actuator"
    PHYSICAL_OUTPUT = "physical_output"
    DELIVERY_RECEIPT = "delivery_receipt"


class EvidencePhase(StrEnum):
    """Increasing authority of one timing-evidence campaign."""

    REPLAY = "replay"
    LOOPBACK = "loopback"
    INSTRUMENTED = "instrumented"


class TimestampAuthority(StrEnum):
    """Whether timestamps were observed, estimated, or unavailable."""

    MEASURED = "measured"
    INFERRED = "inferred"
    UNAVAILABLE = "unavailable"


class TimingFaultKind(StrEnum):
    """Required timing failure classes."""

    DRIFT = "drift"
    STALL = "stall"
    LOSS = "loss"
    BUFFERING = "buffering"
    CLOCK_RESET = "clock_reset"


class TimingResultState(StrEnum):
    """Evidence decision for one stage or the declared total budget."""

    WITHIN_BUDGET = "within_budget"
    EXCEEDS_BUDGET = "exceeds_budget"
    INSUFFICIENT_EVIDENCE = "insufficient_evidence"


class TimingThreshold(FrozenModel):
    """Prespecified limits for one exact timing stage."""

    stage: TimingStage
    maximum_latency_ns: WireInteger
    maximum_uncertainty_ns: WireInteger
    maximum_absolute_drift_ppb: WireInteger
    maximum_stall_ns: WireInteger
    maximum_buffering_ns: WireInteger
    maximum_loss_fraction: Ratio
    minimum_observations: Annotated[int, Field(ge=1, le=1_000_000)]


class TimingBudget(FrozenModel):
    """Complete ordered per-stage and conservative total error budget."""

    budget_id: Identifier
    thresholds: tuple[TimingThreshold, ...] = Field(min_length=8, max_length=8)
    maximum_total_latency_ns: WireInteger
    maximum_total_uncertainty_ns: WireInteger

    @model_validator(mode="after")
    def complete_stage_inventory(self) -> TimingBudget:
        """Require exactly one threshold in canonical path order."""
        if [item.stage for item in self.thresholds] != list(TimingStage):
            raise ValueError("timing thresholds must follow the complete stage order")
        return self


class TimingObservation(FrozenModel):
    """One raw stage interval with explicit timestamp authority."""

    trace_id: Identifier
    stage: TimingStage
    authority: TimestampAuthority
    started_at: TimePoint | None = None
    completed_at: TimePoint | None = None
    tick_period_numerator_ns: PositiveWireInteger | None = None
    tick_period_denominator: PositiveWireInteger | None = None
    correction_ref: Identifier | None = None
    unavailable_reason: Label | None = None
    drift_ppb: SignedWireInteger | None = None
    buffering_ns: WireInteger = 0
    stall_ns: WireInteger = 0

    @model_validator(mode="after")
    def validate_authority(self) -> TimingObservation:
        """Prevent absent or estimated time from masquerading as measurement."""
        if self.authority is TimestampAuthority.UNAVAILABLE:
            if self.started_at is not None or self.completed_at is not None:
                raise ValueError("unavailable timing cannot carry timestamps")
            if (
                self.tick_period_numerator_ns is not None
                or self.tick_period_denominator is not None
            ):
                raise ValueError("unavailable timing cannot carry a tick period")
            if self.unavailable_reason is None:
                raise ValueError("unavailable timing requires a reason")
            if self.correction_ref is not None or self.drift_ppb is not None:
                raise ValueError("unavailable timing cannot carry clock correction")
            return self
        if self.started_at is None or self.completed_at is None:
            raise ValueError("available timing requires start and completion timestamps")
        if self.tick_period_numerator_ns is None or self.tick_period_denominator is None:
            raise ValueError("available timing requires an exact tick period")
        if self.unavailable_reason is not None:
            raise ValueError("available timing cannot carry an unavailable reason")
        if (
            self.started_at.domain_id != self.completed_at.domain_id
            or self.started_at.epoch_id != self.completed_at.epoch_id
        ):
            raise ValueError("timing interval requires one aligned clock epoch")
        if self.completed_at.ticks < self.started_at.ticks:
            raise ValueError("timing completion cannot precede its start")
        ticks = self.completed_at.ticks - self.started_at.ticks
        latency_ns = (
            ticks * self.tick_period_numerator_ns + self.tick_period_denominator - 1
        ) // self.tick_period_denominator
        if latency_ns > MAX_WIRE_INTEGER:
            raise ValueError("timing interval exceeds the safe wire range")
        if self.started_at.uncertainty_ns + self.completed_at.uncertainty_ns > MAX_WIRE_INTEGER:
            raise ValueError("timing uncertainty exceeds the safe wire range")
        if self.authority is TimestampAuthority.INFERRED:
            if self.correction_ref is None:
                raise ValueError("inferred timing requires a correction reference")
            if any(
                point.origin is not TimeOrigin.CORRECTED_ESTIMATE
                for point in (self.started_at, self.completed_at)
            ):
                raise ValueError("inferred timing requires corrected-estimate timestamps")
        elif self.correction_ref is not None:
            raise ValueError("measured timing cannot cite an inference correction")
        return self


def timing_observation_latency_ns(observation: TimingObservation) -> int | None:
    """Return the conservative integer-nanosecond duration of one interval."""
    if observation.authority is TimestampAuthority.UNAVAILABLE:
        return None
    started_at = cast(TimePoint, observation.started_at)
    completed_at = cast(TimePoint, observation.completed_at)
    numerator = cast(int, observation.tick_period_numerator_ns)
    denominator = cast(int, observation.tick_period_denominator)
    ticks = completed_at.ticks - started_at.ticks
    return (ticks * numerator + denominator - 1) // denominator


class TimingFaultInjection(FrozenModel):
    """One declared deterministic fault and whether the public path detected it."""

    injection_id: Identifier
    trace_id: Identifier
    stage: TimingStage
    kind: TimingFaultKind
    magnitude: Annotated[float, Field(ge=0.0, allow_inf_nan=False)]
    unit: Label
    detected: bool
    detection_ref: Identifier | None = None

    @model_validator(mode="after")
    def validate_detection(self) -> TimingFaultInjection:
        """Bind a detection receipt exactly to detected faults."""
        if self.detected != (self.detection_ref is not None):
            raise ValueError("fault detection requires exactly one detection reference")
        return self


class TimingQualificationRequest(FrozenModel):
    """Bounded raw evidence submitted to deterministic timing analysis."""

    report_id: Identifier | None = None
    measure_qualification_id: Identifier
    base_revision: Annotated[int, Field(ge=1, le=2**31 - 1)]
    base_revision_sha256: Digest
    exact_setup_ref: Identifier
    phase: EvidencePhase
    budget: TimingBudget
    observations: tuple[TimingObservation, ...] = Field(min_length=1, max_length=100_000)
    fault_injections: tuple[TimingFaultInjection, ...] = Field(
        default_factory=tuple,
        max_length=10_000,
    )
    analysis_code_sha256: Digest
    environment_sha256: Digest
    observed_at: datetime
    expires_at: datetime

    @field_validator("observed_at", "expires_at")
    @classmethod
    def aware_time(cls, value: datetime) -> datetime:
        """Normalize campaign timestamps to UTC."""
        if value.tzinfo is None or value.utcoffset() is None:
            raise ValueError("timing qualification timestamps require a UTC offset")
        return value.astimezone(UTC)

    @model_validator(mode="after")
    def validate_campaign(self) -> TimingQualificationRequest:
        """Require bounded expiry, unique traces and resolvable injections."""
        if self.expires_at <= self.observed_at:
            raise ValueError("timing qualification expiry must follow observation")
        keys = [(item.trace_id, item.stage) for item in self.observations]
        if len(keys) != len(set(keys)):
            raise ValueError("each trace may contain one observation per timing stage")
        trace_ids = {item.trace_id for item in self.observations}
        injection_ids = [item.injection_id for item in self.fault_injections]
        if len(injection_ids) != len(set(injection_ids)):
            raise ValueError("fault injection ids must be unique")
        if any(item.trace_id not in trace_ids for item in self.fault_injections):
            raise ValueError("fault injection trace is absent from observations")
        return self


class StageTimingResult(FrozenModel):
    """Derived evidence for one stage; callers cannot supply it as input."""

    stage: TimingStage
    state: TimingResultState
    observation_count: Annotated[int, Field(ge=0)]
    measured_count: Annotated[int, Field(ge=0)]
    inferred_count: Annotated[int, Field(ge=0)]
    unavailable_count: Annotated[int, Field(ge=0)]
    maximum_latency_ns: WireInteger | None
    p95_latency_ns: WireInteger | None
    maximum_uncertainty_ns: WireInteger | None
    maximum_absolute_drift_ppb: WireInteger | None
    maximum_stall_ns: WireInteger
    maximum_buffering_ns: WireInteger
    loss_fraction: Ratio
    detected_faults: Annotated[int, Field(ge=0)]
    undetected_faults: Annotated[int, Field(ge=0)]
    limitations: tuple[Label, ...] = Field(default_factory=tuple, max_length=64)

    @model_validator(mode="after")
    def validate_counts(self) -> StageTimingResult:
        """Require a complete and internally consistent trace census."""
        classified = self.measured_count + self.inferred_count + self.unavailable_count
        if classified != self.observation_count:
            raise ValueError("timing result authority counts must cover observations")
        if self.state is TimingResultState.WITHIN_BUDGET and self.limitations:
            raise ValueError("within-budget timing cannot retain limitations")
        if self.state is not TimingResultState.WITHIN_BUDGET and not self.limitations:
            raise ValueError("non-passing timing requires limitations")
        return self


class TotalTimingResult(FrozenModel):
    """Conservative sum across the complete ordered timing path."""

    state: TimingResultState
    maximum_latency_ns: WireInteger | None
    p95_latency_ns: WireInteger | None
    maximum_uncertainty_ns: WireInteger | None
    limitations: tuple[Label, ...] = Field(default_factory=tuple, max_length=128)


class TimingQualificationReport(FrozenModel):
    """Canonical immutable analysis report for registry composition."""

    schema_id: Literal["fluctara.timing-qualification.v1"] = Field(alias="schema")
    report_id: Identifier
    measure_qualification_id: Identifier
    base_revision: Annotated[int, Field(ge=1, le=2**31 - 1)]
    base_revision_sha256: Digest
    exact_setup_ref: Identifier
    phase: EvidencePhase
    budget: TimingBudget
    stages: tuple[StageTimingResult, ...] = Field(min_length=8, max_length=8)
    total: TotalTimingResult
    trace_count: Annotated[int, Field(ge=1)]
    analysis_code_sha256: Digest
    environment_sha256: Digest
    observed_at: datetime
    expires_at: datetime
    report_sha256: Digest

    @field_validator("observed_at", "expires_at")
    @classmethod
    def aware_time(cls, value: datetime) -> datetime:
        """Normalize externally parsed report timestamps to UTC."""
        if value.tzinfo is None or value.utcoffset() is None:
            raise ValueError("timing qualification timestamps require a UTC offset")
        return value.astimezone(UTC)

    @model_validator(mode="after")
    def validate_report(self) -> TimingQualificationReport:
        """Verify stage order and canonical digest."""
        if [item.stage for item in self.stages] != list(TimingStage):
            raise ValueError("timing results must follow the complete stage order")
        if any(item.observation_count != self.trace_count for item in self.stages):
            raise ValueError("every timing stage must account for every trace")
        if self.expires_at <= self.observed_at:
            raise ValueError("timing qualification expiry must follow observation")
        if self.report_sha256 != timing_report_digest(self):
            raise ValueError("timing report digest does not match canonical content")
        return self


def timing_report_digest(report: TimingQualificationReport) -> str:
    """Return canonical SHA-256 excluding the digest field itself."""
    payload = report.model_dump(mode="json", by_alias=True, exclude={"report_sha256"})
    encoded = json.dumps(payload, sort_keys=True, separators=(",", ":")).encode()
    return hashlib.sha256(encoded).hexdigest()


def parse_timing_report(
    value: str | bytes | Mapping[str, object],
) -> TimingQualificationReport:
    """Parse a strict verified timing report from JSON or a mapping."""
    if isinstance(value, (str, bytes)):
        return TimingQualificationReport.model_validate_json(value)
    return TimingQualificationReport.model_validate(value)


def canonical_timing_report_json(report: TimingQualificationReport) -> str:
    """Serialize one verified report as deterministic UTF-8 JSON."""
    return json.dumps(
        report.model_dump(mode="json", by_alias=True),
        sort_keys=True,
        separators=(",", ":"),
        ensure_ascii=False,
    )


def loopback_exact_setup_ref(
    output_device_label: str,
    sample_rate_hz: int,
    probe_kind: str,
) -> str:
    """Derive the canonical ``exact_setup_ref`` identifier for one acoustic loopback setup.

    Parameters
    ----------
    output_device_label : str
        Human-readable label of the tested headphones or output route.
    sample_rate_hz : int
        AudioContext or host sample rate in hertz.
    probe_kind : str
        Probe waveform family (``"golay_pair_2048"`` or ``"mls_2047"``).

    Returns
    -------
    str
        Canonical lowercase ``Identifier`` matching Rust ``loopback_exact_setup_ref``.
    """
    trimmed = output_device_label.strip()
    preimage = f"{trimmed}\0{sample_rate_hz}\0{probe_kind}".encode()
    digest16 = hashlib.sha256(preimage).hexdigest()[:16]
    probe_slug = "golay2048" if probe_kind == "golay_pair_2048" else "mls2047"
    return f"audio.loopback:{probe_slug}:{sample_rate_hz}hz:{digest16}"
