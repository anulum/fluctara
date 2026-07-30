# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Capability Discovery Contracts
"""Versioned device-capability discovery and negotiation contracts.

The contract records observed runtime capabilities rather than inferring them
from a marketing model name. It represents sensor and actuator channels,
formats, rates, clock quality, telemetry, calibration, physical limits, sites,
permissions, transports, software versions and degraded modes. Qualification
remains an explicit bounded claim; discovery alone never promotes a device,
setup, intervention or human effect to qualified status.
"""

from __future__ import annotations

import json
import math
from collections.abc import Mapping
from enum import StrEnum
from typing import Annotated, Literal, Self

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from fluctara.contracts.actuation import LimitCertainty, QualificationState

CAPABILITY_DESCRIPTOR_SCHEMA_V1 = "fluctara.capability-descriptor.v1"
CAPABILITY_EVENT_SCHEMA_V1 = "fluctara.capability-event.v1"
CAPABILITY_NEGOTIATION_REQUEST_SCHEMA_V1 = "fluctara.capability-negotiation-request.v1"
CAPABILITY_NEGOTIATION_RESULT_SCHEMA_V1 = "fluctara.capability-negotiation-result.v1"

MAX_WIRE_INTEGER = 9_007_199_254_740_991
MAX_WIRE_TIMESTAMP = 18_446_744_073_709_551_615
MAX_CHANNELS = 256
MAX_FORMATS_PER_CHANNEL = 32
MAX_PERMISSIONS = 64
MAX_TRANSPORTS = 32
MAX_TELEMETRY_ITEMS = 64
MAX_LIMITS = 64
MAX_SITES = 32
MAX_DEGRADED_MODES = 64
MAX_REQUIREMENTS = 256
MAX_REASON_LENGTH = 512

Identifier = Annotated[
    str,
    Field(min_length=1, max_length=96, pattern=r"^[a-z0-9][a-z0-9._:/+-]*$"),
]
VersionString = Annotated[
    str,
    Field(min_length=1, max_length=96, pattern=r"^[A-Za-z0-9][A-Za-z0-9._+:-]*$"),
]
WireTimestamp = Annotated[int, Field(ge=0, le=MAX_WIRE_TIMESTAMP)]
PositiveRate = Annotated[float, Field(gt=0.0, le=1_000_000_000.0)]


class StrictModel(BaseModel):
    """Base for closed v1 capability records."""

    model_config = ConfigDict(extra="forbid", populate_by_name=True)


class FrozenModel(StrictModel):
    """Base for immutable v1 capability records."""

    model_config = ConfigDict(extra="forbid", populate_by_name=True, frozen=True)


class CapabilityRole(StrEnum):
    """Direction of a discovered channel."""

    SENSOR = "sensor"
    ACTUATOR = "actuator"


class DiscoveryAuthority(StrEnum):
    """Authority that supplied one capability observation."""

    MEASURED = "measured"
    DEVICE_REPORTED = "device_reported"
    ADAPTER_REPORTED = "adapter_reported"
    REPLAY = "replay"
    SIMULATED = "simulated"
    UNAVAILABLE = "unavailable"


class DeviceCapabilityState(StrEnum):
    """Current runtime availability of a discovered device."""

    PRESENT = "present"
    DEGRADED = "degraded"
    PERMISSION_LOST = "permission_lost"
    FIRMWARE_DRIFT = "firmware_drift"
    DISCONNECTED = "disconnected"
    UNAVAILABLE = "unavailable"


class PermissionState(StrEnum):
    """Observed state of one runtime permission."""

    GRANTED = "granted"
    DENIED = "denied"
    PROMPT_REQUIRED = "prompt_required"
    UNAVAILABLE = "unavailable"


class CalibrationState(StrEnum):
    """Observed calibration state for one channel."""

    CURRENT = "current"
    EXPIRED = "expired"
    MISSING = "missing"
    NOT_APPLICABLE = "not_applicable"
    UNKNOWN = "unknown"


class TransportKind(StrEnum):
    """Transport used to reach a capability."""

    USB = "usb"
    SERIAL = "serial"
    BLE = "ble"
    WIFI = "wifi"
    LOCAL_API = "local_api"
    CLOUD_API = "cloud_api"
    FILE = "file"
    REPLAY = "replay"
    SYNTHETIC = "synthetic"
    OTHER = "other"


class SampleType(StrEnum):
    """Scalar representation used by a channel format."""

    FLOAT32 = "float32"
    FLOAT64 = "float64"
    INT16 = "int16"
    INT24 = "int24"
    INT32 = "int32"
    UINT8 = "uint8"
    BOOLEAN = "boolean"
    EVENT = "event"
    STRUCTURED = "structured"


class ByteOrder(StrEnum):
    """Byte order of a binary channel format."""

    LITTLE_ENDIAN = "little_endian"
    BIG_ENDIAN = "big_endian"
    NOT_APPLICABLE = "not_applicable"


class ClockSynchronization(StrEnum):
    """Observed clock-alignment mechanism."""

    PTP = "ptp"
    NTP = "ntp"
    HOST_ALIGNED = "host_aligned"
    DEVICE_MONOTONIC = "device_monotonic"
    UNSYNCHRONIZED = "unsynchronized"
    UNKNOWN = "unknown"


class DiscoveryEventType(StrEnum):
    """State transition in the discovery protocol."""

    HOT_PLUGGED = "hot_plugged"
    PERMISSION_LOST = "permission_lost"
    FIRMWARE_DRIFT = "firmware_drift"
    DISCONNECTED = "disconnected"
    RECONNECTED = "reconnected"


class DeviceIdentity(FrozenModel):
    """Runtime identity separated from optional marketing metadata."""

    runtime_device_id: Identifier
    manufacturer: str | None = Field(default=None, min_length=1, max_length=128)
    model_name: str | None = Field(default=None, min_length=1, max_length=128)
    hardware_revision: VersionString | None = None
    firmware_version: VersionString | None = None
    application_version: VersionString | None = None
    catalogue_type: Identifier | None = None
    unknown_device: bool = False


class RateRange(FrozenModel):
    """Supported sampling or command-rate interval in hertz."""

    minimum_hz: PositiveRate
    maximum_hz: PositiveRate
    preferred_hz: PositiveRate | None = None
    supported_hz: tuple[PositiveRate, ...] = Field(default=(), max_length=64)

    @field_validator("minimum_hz", "maximum_hz", "preferred_hz")
    @classmethod
    def validate_finite_rate(cls, value: float | None) -> float | None:
        """Reject non-finite rates before range negotiation."""

        if value is not None and not math.isfinite(value):
            raise ValueError("rate must be finite")
        return value

    @field_validator("supported_hz")
    @classmethod
    def validate_supported_rates(cls, values: tuple[float, ...]) -> tuple[float, ...]:
        """Require finite, unique and ascending discrete rates."""

        if any(not math.isfinite(value) for value in values):
            raise ValueError("supported_hz values must be finite")
        if tuple(sorted(set(values))) != values:
            raise ValueError("supported_hz must be unique and ascending")
        return values

    @model_validator(mode="after")
    def validate_interval(self) -> Self:
        """Require preferred and discrete rates to lie within the interval."""

        if self.maximum_hz < self.minimum_hz:
            raise ValueError("maximum_hz must be greater than or equal to minimum_hz")
        if self.preferred_hz is not None and not (
            self.minimum_hz <= self.preferred_hz <= self.maximum_hz
        ):
            raise ValueError("preferred_hz must lie inside the supported interval")
        if any(value < self.minimum_hz or value > self.maximum_hz for value in self.supported_hz):
            raise ValueError("supported_hz values must lie inside the supported interval")
        return self


class DataFormat(FrozenModel):
    """One concrete wire format supported by a channel."""

    format_id: Identifier
    media_type: Annotated[str, Field(min_length=3, max_length=128)]
    sample_type: SampleType
    channel_count: Annotated[int, Field(ge=1, le=4_096)]
    byte_order: ByteOrder = ByteOrder.NOT_APPLICABLE
    layout: str | None = Field(default=None, min_length=1, max_length=128)


class ClockDescriptor(FrozenModel):
    """Observed timestamp source and error ceiling."""

    clock_id: Identifier
    domain: Identifier
    synchronization: ClockSynchronization
    resolution_ns: Annotated[int, Field(ge=1, le=MAX_WIRE_INTEGER)]
    maximum_error_ns: WireTimestamp
    drift_ppm: Annotated[float, Field(ge=0.0, le=1_000_000.0)]
    authority: DiscoveryAuthority

    @field_validator("drift_ppm")
    @classmethod
    def validate_finite_drift(cls, value: float) -> float:
        """Reject non-finite drift estimates."""

        if not math.isfinite(value):
            raise ValueError("drift_ppm must be finite")
        return value

    @model_validator(mode="after")
    def validate_authority(self) -> Self:
        """Keep unavailable clocks explicitly unknown."""

        if self.authority is DiscoveryAuthority.UNAVAILABLE and (
            self.synchronization is not ClockSynchronization.UNKNOWN
            or self.maximum_error_ns != MAX_WIRE_INTEGER
        ):
            raise ValueError("unavailable clock authority requires unknown unbounded alignment")
        return self


class TelemetryDescriptor(FrozenModel):
    """One delivery or health telemetry quantity exposed by a device."""

    telemetry_id: Identifier
    quantity: Identifier
    unit: Annotated[str, Field(min_length=1, max_length=64)]
    available: bool
    authority: DiscoveryAuthority
    rate: RateRange | None = None

    @model_validator(mode="after")
    def validate_availability(self) -> Self:
        """Keep unavailable telemetry separate from observed telemetry."""

        if self.available and self.authority is DiscoveryAuthority.UNAVAILABLE:
            raise ValueError("available telemetry cannot have unavailable authority")
        if not self.available and (
            self.authority is not DiscoveryAuthority.UNAVAILABLE or self.rate is not None
        ):
            raise ValueError("unavailable telemetry requires unavailable authority and no rate")
        return self


class CalibrationDescriptor(FrozenModel):
    """Calibration state and provenance for one channel."""

    state: CalibrationState
    calibration_id: Identifier | None = None
    observed_at_ns: WireTimestamp | None = None
    expires_at_ns: WireTimestamp | None = None
    authority: DiscoveryAuthority
    source_ref: str | None = Field(default=None, min_length=1, max_length=256)

    @model_validator(mode="after")
    def validate_calibration(self) -> Self:
        """Require provenance for current calibration and coherent expiry."""

        if self.state is CalibrationState.CURRENT and (
            self.calibration_id is None
            or self.observed_at_ns is None
            or self.source_ref is None
            or self.authority is DiscoveryAuthority.UNAVAILABLE
        ):
            raise ValueError("current calibration requires id, time, source and authority")
        if (
            self.observed_at_ns is not None
            and self.expires_at_ns is not None
            and self.expires_at_ns < self.observed_at_ns
        ):
            raise ValueError("calibration expiry cannot precede observation")
        return self


class PhysicalLimit(FrozenModel):
    """Declared physical quantity bound and its evidence certainty."""

    limit_id: Identifier
    quantity: Identifier
    unit: Annotated[str, Field(min_length=1, max_length=64)]
    minimum: float | None = None
    maximum: float | None = None
    certainty: LimitCertainty
    source_ref: str | None = Field(default=None, min_length=1, max_length=256)

    @field_validator("minimum", "maximum")
    @classmethod
    def validate_finite_bound(cls, value: float | None) -> float | None:
        """Reject non-finite physical bounds."""

        if value is not None and not math.isfinite(value):
            raise ValueError("physical limit bounds must be finite")
        return value

    @model_validator(mode="after")
    def validate_bounds(self) -> Self:
        """Require at least one coherent physical bound."""

        if self.minimum is None and self.maximum is None:
            raise ValueError("physical limit requires a minimum or maximum")
        if self.minimum is not None and self.maximum is not None and self.maximum < self.minimum:
            raise ValueError("physical limit maximum cannot be below minimum")
        if self.certainty is LimitCertainty.QUALIFIED_DEVICE_PROFILE and self.source_ref is None:
            raise ValueError("qualified device limits require a source reference")
        return self


class PermissionDescriptor(FrozenModel):
    """Runtime permission required by one or more channels."""

    permission_id: Identifier
    state: PermissionState
    scope: Annotated[str, Field(min_length=1, max_length=128)]
    observed_at_ns: WireTimestamp


class TransportDescriptor(FrozenModel):
    """Observed transport available to reach device channels."""

    transport_id: Identifier
    kind: TransportKind
    protocol: Annotated[str, Field(min_length=1, max_length=128)]
    bidirectional: bool
    encrypted: bool
    authority: DiscoveryAuthority


class DegradedMode(FrozenModel):
    """Bounded capability reduction active under a named condition."""

    mode_id: Identifier
    reason: Annotated[str, Field(min_length=1, max_length=MAX_REASON_LENGTH)]
    disabled_channel_ids: tuple[Identifier, ...] = Field(default=(), max_length=MAX_CHANNELS)
    maximum_rate_hz: PositiveRate | None = None


class CapabilityChannel(FrozenModel):
    """Discovered sensor or actuator channel."""

    channel_id: Identifier
    role: CapabilityRole
    modality_id: Identifier
    site_ids: tuple[Identifier, ...] = Field(min_length=1, max_length=MAX_SITES)
    rate: RateRange
    formats: tuple[DataFormat, ...] = Field(min_length=1, max_length=MAX_FORMATS_PER_CHANNEL)
    clock: ClockDescriptor
    transport_ids: tuple[Identifier, ...] = Field(min_length=1, max_length=MAX_TRANSPORTS)
    permission_ids: tuple[Identifier, ...] = Field(default=(), max_length=MAX_PERMISSIONS)
    telemetry: tuple[TelemetryDescriptor, ...] = Field(default=(), max_length=MAX_TELEMETRY_ITEMS)
    calibration: CalibrationDescriptor
    limits: tuple[PhysicalLimit, ...] = Field(default=(), max_length=MAX_LIMITS)
    qualification_state: QualificationState
    degraded_mode_ids: tuple[Identifier, ...] = Field(default=(), max_length=MAX_DEGRADED_MODES)

    @model_validator(mode="after")
    def validate_channel(self) -> Self:
        """Require unique nested identities and role-compatible qualification."""

        _require_unique(tuple(item.format_id for item in self.formats), "format_id")
        _require_unique(self.transport_ids, "transport_id")
        _require_unique(self.permission_ids, "permission_id")
        _require_unique(tuple(item.telemetry_id for item in self.telemetry), "telemetry_id")
        _require_unique(tuple(item.limit_id for item in self.limits), "limit_id")
        _require_unique(self.site_ids, "site_id")
        _require_unique(self.degraded_mode_ids, "degraded_mode_id")
        if (
            self.role is CapabilityRole.SENSOR
            and self.qualification_state is not QualificationState.PASSIVE_READ_ONLY
        ):
            raise ValueError("sensor channels require passive_read_only qualification")
        if (
            self.role is CapabilityRole.ACTUATOR
            and self.qualification_state is QualificationState.PASSIVE_READ_ONLY
        ):
            raise ValueError("actuator channels cannot use passive_read_only qualification")
        return self


class CapabilityDescriptor(StrictModel):
    """Versioned snapshot of one device's discovered runtime capabilities."""

    schema_id: Literal["fluctara.capability-descriptor.v1"] = Field(alias="schema")
    descriptor_id: Identifier
    revision: Annotated[int, Field(ge=1, le=MAX_WIRE_INTEGER)]
    observed_at_ns: WireTimestamp
    identity: DeviceIdentity
    state: DeviceCapabilityState
    authority: DiscoveryAuthority
    permissions: tuple[PermissionDescriptor, ...] = Field(default=(), max_length=MAX_PERMISSIONS)
    transports: tuple[TransportDescriptor, ...] = Field(default=(), max_length=MAX_TRANSPORTS)
    channels: tuple[CapabilityChannel, ...] = Field(default=(), max_length=MAX_CHANNELS)
    degraded_modes: tuple[DegradedMode, ...] = Field(default=(), max_length=MAX_DEGRADED_MODES)

    @model_validator(mode="after")
    def validate_descriptor(self) -> Self:
        """Validate cross-references, authority and unknown-device ceilings."""

        permission_ids = tuple(item.permission_id for item in self.permissions)
        transport_ids = tuple(item.transport_id for item in self.transports)
        channel_ids = tuple(item.channel_id for item in self.channels)
        degraded_mode_ids = tuple(item.mode_id for item in self.degraded_modes)
        _require_unique(permission_ids, "permission_id")
        _require_unique(transport_ids, "transport_id")
        _require_unique(channel_ids, "channel_id")
        _require_unique(degraded_mode_ids, "degraded_mode_id")
        permission_set = set(permission_ids)
        transport_set = set(transport_ids)
        degraded_mode_set = set(degraded_mode_ids)
        channel_set = set(channel_ids)
        for channel in self.channels:
            if not set(channel.permission_ids) <= permission_set:
                raise ValueError(f"channel {channel.channel_id} references an unknown permission")
            if not set(channel.transport_ids) <= transport_set:
                raise ValueError(f"channel {channel.channel_id} references an unknown transport")
            if not set(channel.degraded_mode_ids) <= degraded_mode_set:
                raise ValueError(
                    f"channel {channel.channel_id} references an unknown degraded mode"
                )
        for mode in self.degraded_modes:
            if not set(mode.disabled_channel_ids) <= channel_set:
                raise ValueError(f"degraded mode {mode.mode_id} references an unknown channel")
        if self.identity.runtime_device_id != self.descriptor_id:
            raise ValueError("descriptor_id must equal identity.runtime_device_id")
        if self.state in {
            DeviceCapabilityState.PRESENT,
            DeviceCapabilityState.DEGRADED,
        } and (self.authority is DiscoveryAuthority.UNAVAILABLE or not self.channels):
            raise ValueError("present or degraded descriptors require observed channels")
        if self.authority is DiscoveryAuthority.UNAVAILABLE and (
            self.state is not DeviceCapabilityState.UNAVAILABLE or self.channels
        ):
            raise ValueError("unavailable authority requires unavailable state and no channels")
        if self.state is DeviceCapabilityState.PERMISSION_LOST and not any(
            permission.state is PermissionState.DENIED for permission in self.permissions
        ):
            raise ValueError("permission_lost state requires a denied permission")
        if self.identity.unknown_device:
            for channel in self.channels:
                if (
                    channel.role is CapabilityRole.ACTUATOR
                    and channel.qualification_state is not QualificationState.UNQUALIFIED_OUTPUT
                ):
                    raise ValueError("unknown-device actuators must remain unqualified_output")
        return self


class DiscoveryEvent(StrictModel):
    """One monotonic discovery-state transition."""

    schema_id: Literal["fluctara.capability-event.v1"] = Field(alias="schema")
    event_id: Identifier
    device_id: Identifier
    revision: Annotated[int, Field(ge=1, le=MAX_WIRE_INTEGER)]
    observed_at_ns: WireTimestamp
    event_type: DiscoveryEventType
    permission_id: Identifier | None = None
    firmware_version: VersionString | None = None
    reason: str | None = Field(default=None, min_length=1, max_length=MAX_REASON_LENGTH)
    descriptor: CapabilityDescriptor | None = None

    @model_validator(mode="after")
    def validate_event(self) -> Self:
        """Require the payload needed by each state transition."""

        descriptor_event = self.event_type in {
            DiscoveryEventType.HOT_PLUGGED,
            DiscoveryEventType.RECONNECTED,
        }
        if descriptor_event:
            if self.descriptor is None:
                raise ValueError(f"{self.event_type.value} requires a descriptor")
            if self.descriptor.descriptor_id != self.device_id:
                raise ValueError("event and descriptor device ids must match")
            if self.descriptor.revision != self.revision:
                raise ValueError("event and descriptor revisions must match")
        elif self.descriptor is not None:
            raise ValueError(f"{self.event_type.value} cannot carry a descriptor")
        if self.event_type is DiscoveryEventType.PERMISSION_LOST and self.permission_id is None:
            raise ValueError("permission_lost requires permission_id")
        if self.event_type is DiscoveryEventType.FIRMWARE_DRIFT and self.firmware_version is None:
            raise ValueError("firmware_drift requires firmware_version")
        if self.event_type is DiscoveryEventType.DISCONNECTED and self.reason is None:
            raise ValueError("disconnected requires a reason")
        return self


class CapabilityRequirement(FrozenModel):
    """One channel requirement supplied by a runtime consumer."""

    requirement_id: Identifier
    role: CapabilityRole
    modality_id: Identifier
    acceptable_format_ids: tuple[Identifier, ...] = Field(
        min_length=1, max_length=MAX_FORMATS_PER_CHANNEL
    )
    minimum_rate_hz: PositiveRate
    maximum_rate_hz: PositiveRate
    site_ids: tuple[Identifier, ...] = Field(default=(), max_length=MAX_SITES)
    transport_kinds: tuple[TransportKind, ...] = Field(default=(), max_length=MAX_TRANSPORTS)
    required_permission_ids: tuple[Identifier, ...] = Field(default=(), max_length=MAX_PERMISSIONS)
    required_telemetry_ids: tuple[Identifier, ...] = Field(
        default=(), max_length=MAX_TELEMETRY_ITEMS
    )
    maximum_clock_error_ns: WireTimestamp = MAX_WIRE_INTEGER
    require_current_calibration: bool = False
    allow_unqualified: bool = False

    @field_validator("minimum_rate_hz", "maximum_rate_hz")
    @classmethod
    def validate_finite_requirement_rate(cls, value: float) -> float:
        """Reject non-finite negotiated rate bounds."""

        if not math.isfinite(value):
            raise ValueError("requirement rates must be finite")
        return value

    @model_validator(mode="after")
    def validate_requirement(self) -> Self:
        """Require a coherent requirement interval and unique selectors."""

        if self.maximum_rate_hz < self.minimum_rate_hz:
            raise ValueError("maximum_rate_hz must be greater than or equal to minimum_rate_hz")
        _require_unique(self.acceptable_format_ids, "acceptable_format_id")
        _require_unique(self.site_ids, "site_id")
        _require_unique(tuple(item.value for item in self.transport_kinds), "transport_kind")
        _require_unique(self.required_permission_ids, "required_permission_id")
        _require_unique(self.required_telemetry_ids, "required_telemetry_id")
        return self


class CapabilityNegotiationRequest(StrictModel):
    """Request to bind consumer requirements to one descriptor revision."""

    schema_id: Literal["fluctara.capability-negotiation-request.v1"] = Field(alias="schema")
    request_id: Identifier
    device_id: Identifier
    descriptor_revision: Annotated[int, Field(ge=1, le=MAX_WIRE_INTEGER)]
    allow_partial: bool = False
    requirements: tuple[CapabilityRequirement, ...] = Field(
        min_length=1, max_length=MAX_REQUIREMENTS
    )

    @model_validator(mode="after")
    def validate_request(self) -> Self:
        """Require unique requirement identities."""

        _require_unique(
            tuple(requirement.requirement_id for requirement in self.requirements),
            "requirement_id",
        )
        return self


class CapabilitySelection(FrozenModel):
    """Deterministic channel, format, rate and transport selection."""

    requirement_id: Identifier
    channel_id: Identifier
    format_id: Identifier
    rate_hz: PositiveRate
    transport_id: Identifier
    telemetry_ids: tuple[Identifier, ...] = Field(default=(), max_length=MAX_TELEMETRY_ITEMS)
    unqualified: bool


class RejectedCapability(FrozenModel):
    """Requirement rejected by deterministic negotiation."""

    requirement_id: Identifier
    reason_code: Identifier
    detail: Annotated[str, Field(min_length=1, max_length=MAX_REASON_LENGTH)]


class CapabilityNegotiationResult(StrictModel):
    """Persistable result of one deterministic negotiation."""

    schema_id: Literal["fluctara.capability-negotiation-result.v1"] = Field(alias="schema")
    negotiation_id: Identifier
    request_id: Identifier
    device_id: Identifier
    descriptor_id: Identifier
    descriptor_revision: Annotated[int, Field(ge=1, le=MAX_WIRE_INTEGER)]
    descriptor_sha256: Annotated[str, Field(pattern=r"^[0-9a-f]{64}$")]
    negotiated_at_ns: WireTimestamp
    complete: bool
    selections: tuple[CapabilitySelection, ...] = Field(default=(), max_length=MAX_REQUIREMENTS)
    rejections: tuple[RejectedCapability, ...] = Field(default=(), max_length=MAX_REQUIREMENTS)

    @model_validator(mode="after")
    def validate_result(self) -> Self:
        """Require disjoint requirement outcomes and truthful completeness."""

        selected_ids = tuple(item.requirement_id for item in self.selections)
        rejected_ids = tuple(item.requirement_id for item in self.rejections)
        _require_unique(selected_ids, "selected requirement_id")
        _require_unique(rejected_ids, "rejected requirement_id")
        if set(selected_ids) & set(rejected_ids):
            raise ValueError("a requirement cannot be selected and rejected")
        if self.complete != (not self.rejections):
            raise ValueError("complete must be true exactly when no requirements were rejected")
        return self


CapabilityContract = (
    CapabilityDescriptor
    | DiscoveryEvent
    | CapabilityNegotiationRequest
    | CapabilityNegotiationResult
)


def _require_unique(values: tuple[str, ...], label: str) -> None:
    if len(values) != len(set(values)):
        raise ValueError(f"{label} values must be unique")


def canonical_capability_json(contract: CapabilityContract) -> str:
    """Serialise one capability contract to canonical UTF-8 JSON.

    Parameters
    ----------
    contract:
        Validated descriptor, event, negotiation request or result.

    Returns
    -------
    str
        Sorted compact JSON with aliases such as ``schema`` restored.
    """

    return json.dumps(
        contract.model_dump(mode="json", by_alias=True),
        ensure_ascii=False,
        separators=(",", ":"),
        sort_keys=True,
    )


def parse_capability_contract(
    payload: str | bytes | Mapping[str, object],
) -> CapabilityContract:
    """Parse and validate one v1 capability contract.

    Parameters
    ----------
    payload:
        JSON text/bytes or a mapping containing a supported ``schema`` value.

    Returns
    -------
    CapabilityContract
        The validated concrete contract.

    Raises
    ------
    ValueError
        If JSON, schema selection or contract validation fails.
    """

    decoded = json.loads(payload) if isinstance(payload, (str, bytes)) else dict(payload)
    if not isinstance(decoded, dict):
        raise ValueError("capability contract must be a JSON object")
    schema_id = decoded.get("schema")
    if schema_id == CAPABILITY_DESCRIPTOR_SCHEMA_V1:
        return CapabilityDescriptor.model_validate(decoded)
    if schema_id == CAPABILITY_EVENT_SCHEMA_V1:
        return DiscoveryEvent.model_validate(decoded)
    if schema_id == CAPABILITY_NEGOTIATION_REQUEST_SCHEMA_V1:
        return CapabilityNegotiationRequest.model_validate(decoded)
    if schema_id == CAPABILITY_NEGOTIATION_RESULT_SCHEMA_V1:
        return CapabilityNegotiationResult.model_validate(decoded)
    raise ValueError(f"unsupported capability schema: {schema_id!r}")
