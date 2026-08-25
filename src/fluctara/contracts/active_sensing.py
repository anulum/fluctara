# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Active-Sensing Contracts
"""Versioned composition contracts for sensing that emits physical energy.

These records bind existing actuation, measurement, capability, qualification,
authorization, and delivery evidence without changing their v1 wire formats.
Parsing or admission does not establish physical qualification, human safety,
efficacy, clinical evidence, deployment, publication, or release readiness.
"""

from __future__ import annotations

import hashlib
import json
from collections.abc import Mapping
from enum import StrEnum
from typing import Annotated, Any, Literal, Self, TypeAlias

from pydantic import BaseModel, ConfigDict, Field, TypeAdapter, model_validator

from fluctara.contracts.frames import AuthorizationReference, TimePoint

ACTIVE_SENSING_PLAN_SCHEMA_V1 = "fluctara.active-sensing-plan.v1"
ACTIVE_SENSING_ADMISSION_RESULT_SCHEMA_V1 = "fluctara.active-sensing-admission-result.v1"
ACTIVE_SENSING_OBSERVATION_SCHEMA_V1 = "fluctara.active-sensing-observation.v1"

MAX_BINDINGS = 64
MAX_WINDOWS = 256
MAX_BUDGETS = 64
MAX_INTERFERENCE_RULES = 4_096
MAX_REJECTIONS = 256
MAX_FRAME_EVIDENCE = 4_096
MAX_CHANNEL_EVIDENCE = 256
MAX_WIRE_INTEGER = 9_007_199_254_740_991

Identifier = Annotated[
    str,
    Field(min_length=1, max_length=128, pattern=r"^[A-Za-z0-9][A-Za-z0-9._:/+-]*$"),
]
Digest = Annotated[str, Field(pattern=r"^sha256:[0-9a-f]{64}$")]
VersionString = Annotated[str, Field(min_length=1, max_length=128)]
FiniteNonNegative = Annotated[float, Field(ge=0.0, allow_inf_nan=False)]


class StrictModel(BaseModel):
    """Closed immutable base for active-sensing wire records."""

    model_config = ConfigDict(extra="forbid", frozen=True, populate_by_name=True)


class FallbackMode(StrEnum):
    """Fail-closed behavior when active sensing is not admitted."""

    REJECT = "reject"
    PASSIVE_MEASUREMENT_ONLY = "passive_measurement_only"


class AdmissionStatus(StrEnum):
    """Outcome of deterministic active-sensing admission."""

    ACCEPTED = "accepted"
    REJECTED = "rejected"


class EvidenceAvailability(StrEnum):
    """Authority state for one active-emission observation."""

    DECLARED = "declared"
    OBSERVED = "observed"
    UNAVAILABLE = "unavailable"


class MeasurementAttribution(StrEnum):
    """Whether acquired frames can be attributed to observed active emission."""

    ACTIVE_EMISSION_OBSERVED = "active_emission_observed"
    UNATTRIBUTED = "unattributed"
    UNAVAILABLE = "unavailable"


class PlatformIdentity(StrictModel):
    """Exact software platform bound by the qualification target."""

    operating_system: Identifier
    operating_system_version: VersionString
    application_id: Identifier
    application_version: VersionString


class QualificationReference(StrictModel):
    """Immutable qualification claim identity expected at admission."""

    qualification_id: Identifier
    version: Annotated[int, Field(ge=1, le=MAX_WIRE_INTEGER)]
    claim_sha256: Annotated[str, Field(pattern=r"^[0-9a-f]{64}$")]
    allow_limited: bool = False


class CalibrationReferences(StrictModel):
    """Emitter, receiver, and optional interference calibration evidence."""

    emitter: Identifier
    receiver: Identifier
    crosstalk: Identifier | None = None


class ActiveSensingBinding(StrictModel):
    """Bind one active IR channel to emitter and receiver capabilities."""

    binding_id: Identifier
    active_channel_id: Identifier
    emitter_capability_channel_id: Identifier
    receiver_capability_channel_id: Identifier
    measure_id: Identifier
    actuator_id: Identifier
    calibrations: CalibrationReferences
    maximum_clock_error_ns: Annotated[int, Field(ge=0, le=MAX_WIRE_INTEGER)]


class AcquisitionWindow(StrictModel):
    """Acquisition interval relative to the intervention start."""

    window_id: Identifier
    binding_id: Identifier
    input_stream_id: Identifier
    offset_ns: Annotated[int, Field(ge=0, le=MAX_WIRE_INTEGER)]
    duration_ns: Annotated[int, Field(gt=0, le=MAX_WIRE_INTEGER)]
    blanking_ns: Annotated[int, Field(ge=0, le=MAX_WIRE_INTEGER)] = 0
    recovery_ns: Annotated[int, Field(ge=0, le=MAX_WIRE_INTEGER)] = 0
    clock_domain_id: Identifier

    @model_validator(mode="after")
    def validate_local_bounds(self) -> Self:
        """Keep blanking and recovery within the acquisition interval."""

        if self.blanking_ns + self.recovery_ns >= self.duration_ns:
            raise ValueError("blanking and recovery must leave a non-empty acquisition interval")
        return self


class EmissionBudget(StrictModel):
    """Bound duty, command target, and source-calculated exposure."""

    binding_id: Identifier
    quantity_id: Identifier
    unit_ucum: Identifier
    duty_window_ns: Annotated[int, Field(gt=0, le=MAX_WIRE_INTEGER)]
    maximum_on_time_ns: Annotated[int, Field(gt=0, le=MAX_WIRE_INTEGER)]
    maximum_instantaneous: FiniteNonNegative
    exposure_quantity_id: Identifier
    exposure_unit_ucum: Identifier
    planned_exposure: FiniteNonNegative
    maximum_exposure: FiniteNonNegative
    exposure_calculation_sha256: Digest

    @model_validator(mode="after")
    def validate_budget(self) -> Self:
        """Require duty and planned exposure to remain inside the budget."""

        if self.maximum_on_time_ns > self.duty_window_ns:
            raise ValueError("maximum on-time cannot exceed the duty window")
        if self.planned_exposure > self.maximum_exposure:
            raise ValueError("planned exposure exceeds the declared maximum")
        return self


class InterferenceRule(StrictModel):
    """Decision for one active and concurrent intervention-channel pair."""

    active_channel_id: Identifier
    concurrent_channel_id: Identifier
    allowed: bool
    calibration_ref: Identifier | None = None

    @model_validator(mode="after")
    def validate_decision(self) -> Self:
        """Require calibration evidence exactly when overlap is allowed."""

        if self.allowed != (self.calibration_ref is not None):
            raise ValueError("allowed interference requires exactly one calibration reference")
        if self.active_channel_id == self.concurrent_channel_id:
            raise ValueError("interference rule requires two different channels")
        return self


class ActiveStopPolicy(StrictModel):
    """Bound local stop behavior for active emission."""

    maximum_latency_ns: Annotated[int, Field(gt=0, le=MAX_WIRE_INTEGER)]
    acknowledgement_required: Literal[True]
    on_acknowledgement_timeout: Literal["stop"]
    on_permission_loss: Literal["stop"]
    on_disconnect: Literal["stop"]
    on_stale_qualification: Literal["stop"]


class ActiveSensingPlan(StrictModel):
    """Immutable plan composing active emission and signal acquisition."""

    schema_id: Literal["fluctara.active-sensing-plan.v1"] = Field(alias="schema")
    plan_id: Identifier
    protocol_id: Identifier
    protocol_version: VersionString
    ir_id: Identifier
    ir_sha256: Digest
    capability_descriptor_id: Identifier
    capability_revision: Annotated[int, Field(ge=1, le=MAX_WIRE_INTEGER)]
    platform: PlatformIdentity
    qualification: QualificationReference
    authorization_refs: tuple[AuthorizationReference, ...] = Field(min_length=1, max_length=32)
    consent_revision: Identifier
    bindings: tuple[ActiveSensingBinding, ...] = Field(min_length=1, max_length=MAX_BINDINGS)
    acquisition_windows: tuple[AcquisitionWindow, ...] = Field(
        min_length=1,
        max_length=MAX_WINDOWS,
    )
    budgets: tuple[EmissionBudget, ...] = Field(min_length=1, max_length=MAX_BUDGETS)
    interference_rules: tuple[InterferenceRule, ...] = Field(
        default=(),
        max_length=MAX_INTERFERENCE_RULES,
    )
    stop_policy: ActiveStopPolicy
    fallback_mode: FallbackMode
    evidence_ceiling: Identifier

    @model_validator(mode="after")
    def validate_references(self) -> Self:
        """Resolve local identities and require deterministic ordering."""

        binding_ids = _unique_sorted("binding_id", tuple(item.binding_id for item in self.bindings))
        _unique_sorted(
            "authorization authority_id",
            tuple(item.authority_id for item in self.authorization_refs),
        )
        _unique_sorted("window_id", tuple(item.window_id for item in self.acquisition_windows))
        _unique_sorted("budget binding_id", tuple(item.binding_id for item in self.budgets))
        rule_pairs = tuple(
            f"{item.active_channel_id}\n{item.concurrent_channel_id}"
            for item in self.interference_rules
        )
        _unique_sorted("interference pair", rule_pairs)
        known_bindings = set(binding_ids)
        if any(window.binding_id not in known_bindings for window in self.acquisition_windows):
            raise ValueError("acquisition window references an unknown binding")
        if any(budget.binding_id not in known_bindings for budget in self.budgets):
            raise ValueError("emission budget references an unknown binding")
        if {item.binding_id for item in self.budgets} != known_bindings:
            raise ValueError("every active-sensing binding requires one emission budget")
        if not known_bindings <= {item.binding_id for item in self.acquisition_windows}:
            raise ValueError("every active-sensing binding requires an acquisition window")
        return self


class AdmissionRejection(StrictModel):
    """One deterministic reason that prevents active emission."""

    reason_code: Identifier
    subject_id: Identifier
    detail: Annotated[str, Field(min_length=1, max_length=512)]


class ActiveSensingAdmissionResult(StrictModel):
    """Closed accepted or rejected active-sensing admission result."""

    schema_id: Literal["fluctara.active-sensing-admission-result.v1"] = Field(alias="schema")
    status: AdmissionStatus
    plan_id: Identifier
    plan_sha256: Digest
    admission_id: Identifier | None = None
    accepted_binding_ids: tuple[Identifier, ...] = Field(default=(), max_length=MAX_BINDINGS)
    rejections: tuple[AdmissionRejection, ...] = Field(default=(), max_length=MAX_REJECTIONS)
    fallback_mode: FallbackMode

    @model_validator(mode="after")
    def validate_outcome(self) -> Self:
        """Keep accepted and rejected result payloads mutually exclusive."""

        _unique_sorted("accepted binding_id", self.accepted_binding_ids)
        rejection_keys = tuple(f"{item.reason_code}\n{item.subject_id}" for item in self.rejections)
        _unique_sorted("admission rejection", rejection_keys)
        if self.status is AdmissionStatus.ACCEPTED:
            if self.admission_id is None or not self.accepted_binding_ids or self.rejections:
                raise ValueError("accepted admission requires id and bindings without rejections")
        elif self.admission_id is not None or self.accepted_binding_ids or not self.rejections:
            raise ValueError("rejected admission requires only rejection evidence")
        return self


class EmissionChannelEvidence(StrictModel):
    """Observed, declared, or unavailable evidence for one active channel."""

    channel_id: Identifier
    availability: EvidenceAvailability
    delivery_event_ids: tuple[Identifier, ...] = Field(default=(), max_length=MAX_CHANNEL_EVIDENCE)
    reason_code: Identifier | None = None

    @model_validator(mode="after")
    def validate_availability(self) -> Self:
        """Require observed event IDs or a reason for unavailable evidence."""

        _unique_sorted("delivery_event_id", self.delivery_event_ids)
        if self.availability is EvidenceAvailability.OBSERVED:
            if not self.delivery_event_ids or self.reason_code is not None:
                raise ValueError("observed emission requires event ids and no unavailable reason")
        elif self.availability is EvidenceAvailability.UNAVAILABLE:
            if self.reason_code is None or self.delivery_event_ids:
                raise ValueError("unavailable emission requires one reason and no event ids")
        elif self.reason_code is not None:
            raise ValueError("declared emission cannot carry an unavailable reason")
        return self


class AcquiredFrameEvidence(StrictModel):
    """Digest and scientific-time window for one acquired frame."""

    frame_id: Identifier
    frame_sha256: Digest
    stream_id: Identifier
    binding_id: Identifier
    window_start: TimePoint
    window_end: TimePoint

    @model_validator(mode="after")
    def validate_window(self) -> Self:
        """Require an ordered source window in one clock epoch."""

        if (
            self.window_start.domain_id != self.window_end.domain_id
            or self.window_start.epoch_id != self.window_end.epoch_id
            or self.window_start.ticks > self.window_end.ticks
        ):
            raise ValueError("acquired frame window must be ordered in one clock epoch")
        return self


class ActiveSensingObservation(StrictModel):
    """Bind admitted active emission to delivery and acquired-frame evidence."""

    schema_id: Literal["fluctara.active-sensing-observation.v1"] = Field(alias="schema")
    observation_id: Identifier
    admission_id: Identifier
    admission_sha256: Digest
    plan_id: Identifier
    plan_sha256: Digest
    delivery_receipt_id: Identifier
    delivery_receipt_sha256: Digest
    channel_evidence: tuple[EmissionChannelEvidence, ...] = Field(
        min_length=1,
        max_length=MAX_CHANNEL_EVIDENCE,
    )
    frame_evidence: tuple[AcquiredFrameEvidence, ...] = Field(
        default=(),
        max_length=MAX_FRAME_EVIDENCE,
    )
    measurement_attribution: MeasurementAttribution
    fallback_applied: bool
    fallback_mode: FallbackMode | None = None
    stop_reason: Identifier | None = None

    @model_validator(mode="after")
    def validate_evidence(self) -> Self:
        """Prevent unobserved emission from becoming attributed measurement."""

        _unique_sorted(
            "channel evidence channel_id", tuple(item.channel_id for item in self.channel_evidence)
        )
        _unique_sorted(
            "frame evidence frame_id", tuple(item.frame_id for item in self.frame_evidence)
        )
        all_observed = all(
            item.availability is EvidenceAvailability.OBSERVED for item in self.channel_evidence
        )
        if self.measurement_attribution is MeasurementAttribution.ACTIVE_EMISSION_OBSERVED and (
            not all_observed or not self.frame_evidence
        ):
            raise ValueError("active-emission attribution requires observed channels and frames")
        if (
            self.measurement_attribution is MeasurementAttribution.UNAVAILABLE
            and self.frame_evidence
        ):
            raise ValueError("unavailable measurement cannot carry acquired frames")
        if self.fallback_applied != (self.fallback_mode is not None):
            raise ValueError("fallback mode must be present exactly when fallback was applied")
        if self.stop_reason is not None and not self.fallback_applied:
            raise ValueError("stop reason requires an applied fallback")
        return self


ActiveSensingContract: TypeAlias = Annotated[
    ActiveSensingPlan | ActiveSensingAdmissionResult | ActiveSensingObservation,
    Field(discriminator="schema_id"),
]
_ACTIVE_SENSING_ADAPTER: TypeAdapter[ActiveSensingContract] = TypeAdapter(ActiveSensingContract)


def parse_active_sensing_contract(
    data: Mapping[str, Any] | str | bytes,
) -> ActiveSensingContract:
    """Parse one active-sensing plan, admission result, or observation.

    Parameters
    ----------
    data:
        JSON bytes/string or a mapping at the public wire boundary.

    Returns
    -------
    ActiveSensingPlan | ActiveSensingAdmissionResult | ActiveSensingObservation
        Validated closed v1 contract.
    """

    if isinstance(data, (str, bytes)):
        return _ACTIVE_SENSING_ADAPTER.validate_json(data)
    return _ACTIVE_SENSING_ADAPTER.validate_python(data)


def canonical_active_sensing_json(contract: ActiveSensingContract) -> str:
    """Return stable canonical JSON for active-sensing digests.

    Parameters
    ----------
    contract:
        Validated active-sensing contract.

    Returns
    -------
    str
        Compact UTF-8 JSON with sorted keys.
    """

    return json.dumps(
        contract.model_dump(by_alias=True, mode="json"),
        sort_keys=True,
        separators=(",", ":"),
    )


def active_sensing_digest(contract: ActiveSensingContract) -> str:
    """Return the prefixed SHA-256 digest of a validated contract.

    Parameters
    ----------
    contract:
        Validated active-sensing contract.

    Returns
    -------
    str
        Digest in ``sha256:<hex>`` form.
    """

    payload = canonical_active_sensing_json(contract).encode()
    return f"sha256:{hashlib.sha256(payload).hexdigest()}"


def _unique_sorted(field: str, values: tuple[str, ...]) -> tuple[str, ...]:
    """Require a deterministic unique ascending tuple."""

    if tuple(sorted(set(values))) != values:
        raise ValueError(f"{field} must be unique and ascending")
    return values


__all__ = [
    "ACTIVE_SENSING_ADMISSION_RESULT_SCHEMA_V1",
    "ACTIVE_SENSING_OBSERVATION_SCHEMA_V1",
    "ACTIVE_SENSING_PLAN_SCHEMA_V1",
    "AcquiredFrameEvidence",
    "ActiveSensingAdmissionResult",
    "ActiveSensingBinding",
    "ActiveSensingObservation",
    "ActiveSensingPlan",
    "ActiveStopPolicy",
    "AdmissionRejection",
    "AdmissionStatus",
    "CalibrationReferences",
    "EmissionBudget",
    "EmissionChannelEvidence",
    "EvidenceAvailability",
    "FallbackMode",
    "InterferenceRule",
    "MeasurementAttribution",
    "PlatformIdentity",
    "QualificationReference",
    "AcquisitionWindow",
    "active_sensing_digest",
    "canonical_active_sensing_json",
    "parse_active_sensing_contract",
]
