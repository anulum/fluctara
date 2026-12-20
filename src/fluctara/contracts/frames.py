# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Measurement Frame Contract
"""Python boundary for ``fluctara.frame.v1``.

The models mirror ``fluctara_types::frame``. Open metric, unit, site, quality,
and extension identifiers allow future sensorics without asserting that a
represented measure or inferred state is validated. Unknown top-level fields
are preserved, but recursively bounded before the frame enters Fluctara.
"""

from __future__ import annotations

import math
from collections.abc import Mapping
from enum import StrEnum
from typing import Annotated, Any, Literal, Protocol

from pydantic import BaseModel, ConfigDict, Field, TypeAdapter, field_validator, model_validator

FRAME_SCHEMA_V1 = "fluctara.frame.v1"
SCIENTIFIC_TIME_SCHEMA_V1 = "fluctara.scientific-time.v1"
MAX_CHANNELS = 256
MAX_VALUES = 1_048_576
MAX_EVENT_FIELDS = 256
MAX_FEATURES = 4_096
MAX_VECTOR_VALUES = 65_536
MAX_AUTH_REFS = 64
MAX_QUALITY_ITEMS = 256
MAX_MISSING_SPANS = 4_096
MAX_PROVENANCE_REFS = 256
MAX_EXTENSIONS = 64
MAX_EXTENSION_DEPTH = 8
MAX_EXTENSION_NODES = 4_096

Identifier = Annotated[
    str,
    Field(min_length=1, max_length=128, pattern=r"^[^\x00-\x1f\x7f-\x9f]+$"),
]
ShortText = Annotated[
    str,
    Field(min_length=1, max_length=256, pattern=r"^[^\x00-\x1f\x7f-\x9f]+$"),
]


class PrivacyClass(StrEnum):
    """Sensitivity label; it does not itself grant processing authority."""

    PUBLIC = "public"
    PERSONAL = "personal"
    SENSITIVE = "sensitive"
    HEALTH = "health"
    RESEARCH_RESTRICTED = "research_restricted"


class QualitySeverity(StrEnum):
    """Severity of one quality annotation."""

    INFORMATION = "information"
    WARNING = "warning"
    INVALID = "invalid"


class SampleLayout(StrEnum):
    """Ordering of values in a multi-channel payload."""

    SAMPLE_MAJOR = "sample_major"
    CHANNEL_MAJOR = "channel_major"


class TimeRole(StrEnum):
    """Semantic role of a time point."""

    SOURCE_DEVICE = "source_device"
    HOST_RECEIVE = "host_receive"
    EXPERIMENT_CORRECTED = "experiment_corrected"
    UTC_WALL = "utc_wall"
    SYNTHETIC_SIMULATION = "synthetic_simulation"


class TimeOrigin(StrEnum):
    """Origin of a time point."""

    DEVICE_MEASURED = "device_measured"
    HOST_OBSERVED = "host_observed"
    CORRECTED_ESTIMATE = "corrected_estimate"
    WALL_CLOCK_OBSERVED = "wall_clock_observed"
    SYNTHETIC = "synthetic"


class StrictModel(BaseModel):
    """Base for nested records whose wire keys are closed in v1."""

    model_config = ConfigDict(extra="forbid", populate_by_name=True)


class TimePoint(StrictModel):
    """Raw time point referencing a separately registered clock domain."""

    schema_id: Literal["fluctara.scientific-time.v1"] = Field(alias="schema")
    role: TimeRole
    origin: TimeOrigin
    domain_id: Identifier
    epoch_id: Identifier
    ticks: Annotated[int, Field(ge=0, le=2**64 - 1)]
    sequence: Annotated[int, Field(ge=0, le=2**64 - 1)] | None = None
    uncertainty_ns: Annotated[int, Field(ge=0, le=2**64 - 1)]

    @model_validator(mode="after")
    def validate_role_origin(self) -> TimePoint:
        """Reject provenance combinations disallowed by the Rust contract."""
        allowed = {
            (TimeRole.SOURCE_DEVICE, TimeOrigin.DEVICE_MEASURED),
            (TimeRole.HOST_RECEIVE, TimeOrigin.HOST_OBSERVED),
            (TimeRole.EXPERIMENT_CORRECTED, TimeOrigin.CORRECTED_ESTIMATE),
            (TimeRole.UTC_WALL, TimeOrigin.WALL_CLOCK_OBSERVED),
            (TimeRole.UTC_WALL, TimeOrigin.CORRECTED_ESTIMATE),
            (TimeRole.SYNTHETIC_SIMULATION, TimeOrigin.SYNTHETIC),
        }
        if (self.role, self.origin) not in allowed:
            raise ValueError("time role and origin are incompatible")
        return self


class SourceIdentity(StrictModel):
    """Pseudonymous source and device/producer identity."""

    source_id: Identifier
    source_kind: Identifier
    manufacturer: ShortText | None = None
    model: ShortText | None = None
    firmware: ShortText | None = None
    hardware_id_hash: ShortText | None = None
    simulated: bool


class AuthorizationReference(StrictModel):
    """Reference to consent or another owner-approved processing basis."""

    authority_id: Identifier
    purpose_id: Identifier
    basis: Identifier
    policy_version: Identifier


class AxisDescriptor(StrictModel):
    """One bounded axis for vector or spatial sensor channels."""

    index: Annotated[int, Field(ge=0, le=2**16 - 1)]
    axis_id: Identifier
    unit_ucum: Identifier | None = None


class BodySite(StrictModel):
    """Open, explicit body/environment placement descriptor."""

    site_id: Identifier
    laterality: ShortText | None = None
    placement: ShortText | None = None


class ChannelDescriptor(StrictModel):
    """Meaning and units of one signal channel."""

    index: Annotated[int, Field(ge=0, le=2**16 - 1)]
    channel_id: Identifier
    measure_id: Identifier
    unit_ucum: Identifier
    axes: list[AxisDescriptor] = Field(default_factory=list, max_length=MAX_CHANNELS)
    body_site: BodySite | None = None

    @model_validator(mode="after")
    def validate_axes(self) -> ChannelDescriptor:
        """Require unique axis indices."""
        if len({axis.index for axis in self.axes}) != len(self.axes):
            raise ValueError("axis indices must be unique")
        return self


class QualityAnnotation(StrictModel):
    """Machine-readable quality state that remains separate from the value."""

    code: Identifier
    severity: QualitySeverity
    channel_index: Annotated[int, Field(ge=0, le=2**16 - 1)] | None = None
    detail: ShortText | None = None


class MissingSpan(StrictModel):
    """Explicit missing sample interval."""

    offset: Annotated[int, Field(ge=0, le=2**64 - 1)]
    length: Annotated[int, Field(gt=0, le=2**64 - 1)]
    reason: Identifier


class SamplingRate(StrictModel):
    """Exact rational sample rate in hertz."""

    numerator_hz: Annotated[int, Field(gt=0, le=2**64 - 1)]
    denominator: Annotated[int, Field(gt=0, le=2**64 - 1)]


class SamplePayload(StrictModel):
    """Typed, bounded signal payload matching the Rust tagged enum."""

    encoding: Literal["float32", "float64", "int16", "int32"]
    values: list[int | float] = Field(max_length=MAX_VALUES)

    @field_validator("values", mode="before")
    @classmethod
    def refuse_booleans(cls, values: object) -> object:
        """Refuse booleans before numeric coercion turns them into 0 and 1.

        The Rust contract's numeric vectors refuse a JSON ``true``; coercing it here
        would let the two runtimes accept different frames.
        """
        if isinstance(values, list) and any(isinstance(value, bool) for value in values):
            raise ValueError("boolean is not a numeric sample")
        return values

    @model_validator(mode="after")
    def validate_values(self) -> SamplePayload:
        """Reject non-finite floats and out-of-range integers."""
        for value in self.values:
            if self.encoding.startswith("float"):
                if not math.isfinite(float(value)):
                    raise ValueError("floating samples must be finite")
            elif not isinstance(value, int):
                raise ValueError("integer encoding requires integer values")
            elif self.encoding == "int16" and not -(2**15) <= value < 2**15:
                raise ValueError("int16 sample out of range")
            elif self.encoding == "int32" and not -(2**31) <= value < 2**31:
                raise ValueError("int32 sample out of range")
        return self


class TypedValue(StrictModel):
    """Tagged event/feature scalar or numeric vector."""

    kind: Literal["boolean", "integer", "number", "text", "number_vector"]
    value: bool | int | float | str | list[float]

    @field_validator("value", mode="before")
    @classmethod
    def refuse_boolean_vector_items(cls, value: object) -> object:
        """Refuse booleans inside a vector before coercion turns them into 0.0 and 1.0."""
        if isinstance(value, list) and any(isinstance(item, bool) for item in value):
            raise ValueError("typed value does not match kind or bounds")
        return value

    @model_validator(mode="after")
    def validate_kind(self) -> TypedValue:
        """Require a value whose Python type exactly matches its wire tag."""
        value = self.value
        valid = False
        if self.kind == "boolean":
            valid = isinstance(value, bool)
        elif self.kind == "integer":
            valid = isinstance(value, int) and not isinstance(value, bool)
        elif self.kind == "number" and isinstance(value, (int, float)):
            valid = not isinstance(value, bool) and math.isfinite(float(value))
        elif self.kind == "text":
            valid = isinstance(value, str) and 0 < len(value) <= 256
        elif self.kind == "number_vector" and isinstance(value, list):
            valid = len(value) <= MAX_VECTOR_VALUES and all(
                isinstance(item, (int, float))
                and not isinstance(item, bool)
                and math.isfinite(float(item))
                for item in value
            )
        if not valid:
            raise ValueError("typed value does not match kind or bounds")
        return self


class FeatureValue(StrictModel):
    """One derived feature with unit and optional uncertainty."""

    feature_id: Identifier
    unit_ucum: Identifier
    value: TypedValue
    uncertainty: Annotated[float, Field(ge=0, allow_inf_nan=False)] | None = None


class FrameBase(BaseModel):
    """Common versioned header with bounded forward-compatible extras."""

    model_config = ConfigDict(extra="allow", populate_by_name=True)

    schema_id: Literal["fluctara.frame.v1"] = Field(alias="schema")
    frame_id: Identifier
    stream_id: Identifier
    source: SourceIdentity
    time: TimePoint
    privacy_class: PrivacyClass
    authorization_refs: list[AuthorizationReference] = Field(max_length=MAX_AUTH_REFS)
    quality: list[QualityAnnotation] = Field(max_length=MAX_QUALITY_ITEMS)
    calibration_refs: list[Identifier] = Field(max_length=MAX_PROVENANCE_REFS)
    transformation_refs: list[Identifier] = Field(max_length=MAX_PROVENANCE_REFS)

    @model_validator(mode="after")
    def validate_common(self) -> FrameBase:
        """Bound extensions and require simulated source/time agreement."""
        extras = self.__pydantic_extra__ or {}
        _validate_extensions(extras)
        time_is_simulated = self.time.role is TimeRole.SYNTHETIC_SIMULATION
        if self.source.simulated != time_is_simulated:
            raise ValueError("source simulated flag and time role disagree")
        return self


class SignalFrame(FrameBase):
    """A bounded regularly sampled signal frame."""

    frame_type: Literal["signal"]
    sampling_rate: SamplingRate
    sample_count: Annotated[int, Field(gt=0, le=MAX_VALUES)]
    layout: SampleLayout
    channels: list[ChannelDescriptor] = Field(min_length=1, max_length=MAX_CHANNELS)
    samples: SamplePayload
    missing: list[MissingSpan] = Field(max_length=MAX_MISSING_SPANS)

    @model_validator(mode="after")
    def validate_signal(self) -> SignalFrame:
        """Validate payload shape, unique channels, and missing intervals."""
        if self.sample_count * len(self.channels) != len(self.samples.values):
            raise ValueError("signal payload shape mismatch")
        if len({channel.index for channel in self.channels}) != len(self.channels):
            raise ValueError("channel indices must be unique")
        for span in self.missing:
            if span.offset + span.length > self.sample_count:
                raise ValueError("missing span exceeds sample count")
        return self

    @property
    def source_timestamp_ns(self) -> int | None:
        """Return the hardware/source timestamp extension in nanoseconds, if recorded."""
        extras = self.__pydantic_extra__ or {}
        raw = extras.get("source_timestamp_ns")
        if isinstance(raw, int) and not isinstance(raw, bool) and raw >= 0:
            return raw
        return None

    @property
    def clock_drift_ns(self) -> int | None:
        """Return the measured source-versus-host monotonic clock drift in nanoseconds."""
        extras = self.__pydantic_extra__ or {}
        raw = extras.get("clock_drift_ns")
        if isinstance(raw, int) and not isinstance(raw, bool):
            return raw
        return None


class EventFrame(FrameBase):
    """A discrete event with typed fields."""

    frame_type: Literal["event"]
    event_type: Identifier
    duration_ns: Annotated[int, Field(ge=0, le=2**64 - 1)] | None = None
    fields: dict[Identifier, TypedValue]

    @model_validator(mode="after")
    def validate_event(self) -> EventFrame:
        """Bound open event fields."""
        if len(self.fields) > MAX_EVENT_FIELDS:
            raise ValueError("too many event fields")
        return self


class FeatureFrame(FrameBase):
    """Derived features over an explicit source-time window."""

    frame_type: Literal["feature"]
    window_start: TimePoint
    window_end: TimePoint
    features: list[FeatureValue] = Field(min_length=1, max_length=MAX_FEATURES)

    @model_validator(mode="after")
    def validate_window(self) -> FeatureFrame:
        """Require an ordered window in one clock domain and epoch."""
        if (
            self.window_start.domain_id != self.window_end.domain_id
            or self.window_start.epoch_id != self.window_end.epoch_id
            or self.window_start.ticks > self.window_end.ticks
        ):
            raise ValueError("feature window must be ordered in one clock epoch")
        return self


type FrameEnvelope = Annotated[
    SignalFrame | EventFrame | FeatureFrame,
    Field(discriminator="frame_type"),
]
_FRAME_ADAPTER: TypeAdapter[FrameEnvelope] = TypeAdapter(FrameEnvelope)


class LegacySensorReading(Protocol):
    """Structural subset of the existing sensor-fusion record."""

    device: str
    metric: str
    value: float
    timestamp: float
    confidence: float | None


def parse_frame(data: Mapping[str, Any] | str | bytes) -> FrameEnvelope:
    """Parse and validate a frame while preserving bounded unknown fields.

    Parameters
    ----------
    data : Mapping[str, Any] | str | bytes
        JSON bytes/string or a mapping at the trust boundary.

    Returns
    -------
    FrameEnvelope
        A validated v1 frame.
    """
    if isinstance(data, (str, bytes)):
        return _FRAME_ADAPTER.validate_json(data)
    return _FRAME_ADAPTER.validate_python(data)


def adapt_legacy_sensor_reading(
    reading: LegacySensorReading,
    *,
    frame_id: str,
    stream_id: str,
    unit_ucum: str,
    host_receive_time: TimePoint,
    authorization_refs: list[AuthorizationReference],
    verified_source_time: TimePoint | None = None,
) -> SignalFrame:
    """Wrap a legacy reading without inventing device-time provenance.

    Parameters
    ----------
    reading : LegacySensorReading
        Existing ``SensorReading``-compatible value.
    frame_id : str
        Caller-owned bounded identifiers.
    stream_id : str
        Caller-owned bounded identifiers.
    unit_ucum : str
        Explicit unit supplied by the adapter; it is never guessed from metric.
    host_receive_time : TimePoint
        Validated host-monotonic receipt time.
    authorization_refs : list[AuthorizationReference]
        Purpose-bound processing authority references.
    verified_source_time : TimePoint | None
        Optional device time only after device-clock/epoch evidence exists.

    Returns
    -------
    SignalFrame
        One-sample frame. The ambiguous legacy timestamp remains an extension.
    """
    observed_time = verified_source_time or host_receive_time
    quality: list[QualityAnnotation] = []
    if verified_source_time is None:
        quality.append(
            QualityAnnotation(
                code="legacy_clock_unverified",
                severity=QualitySeverity.WARNING,
                channel_index=None,
                detail="legacy timestamp retained but not promoted to device time",
            )
        )
    return SignalFrame.model_validate(
        {
            "schema": FRAME_SCHEMA_V1,
            "frame_type": "signal",
            "frame_id": frame_id,
            "stream_id": stream_id,
            "source": SourceIdentity(
                source_id=reading.device,
                source_kind="legacy.sensor_reading",
                manufacturer=None,
                model=None,
                firmware=None,
                hardware_id_hash=None,
                simulated=observed_time.role is TimeRole.SYNTHETIC_SIMULATION,
            ),
            "time": observed_time,
            "privacy_class": PrivacyClass.HEALTH,
            "authorization_refs": authorization_refs,
            "quality": quality,
            "calibration_refs": [],
            "transformation_refs": [],
            "sampling_rate": SamplingRate(numerator_hz=1, denominator=1),
            "sample_count": 1,
            "layout": SampleLayout.SAMPLE_MAJOR,
            "channels": [
                ChannelDescriptor(
                    index=0,
                    channel_id=reading.metric,
                    measure_id=reading.metric,
                    unit_ucum=unit_ucum,
                    axes=[],
                    body_site=None,
                )
            ],
            "samples": SamplePayload(encoding="float64", values=[reading.value]),
            "missing": [],
            "legacy_timestamp_value": reading.timestamp,
            "legacy_timestamp_clock": "unknown",
            "legacy_confidence": reading.confidence,
        }
    )


def _validate_extensions(extras: Mapping[str, Any]) -> None:
    """Bound unknown data recursively while preserving its values."""
    if len(extras) > MAX_EXTENSIONS:
        raise ValueError("too many extension fields")
    nodes = [0]
    for key, value in extras.items():
        if not key or len(key) > 128 or any(ord(char) < 32 or ord(char) == 127 for char in key):
            raise ValueError("invalid extension key")
        _count_extension(value, depth=1, nodes=nodes)


def _count_extension(value: Any, *, depth: int, nodes: list[int]) -> None:
    """Count JSON-compatible extension nodes and reject excess complexity."""
    nodes[0] += 1
    if depth > MAX_EXTENSION_DEPTH or nodes[0] > MAX_EXTENSION_NODES:
        raise ValueError("extension data exceeds complexity bounds")
    if isinstance(value, Mapping):
        for key, child in value.items():
            if not isinstance(key, str):
                raise ValueError("extension object keys must be strings")
            _count_extension(child, depth=depth + 1, nodes=nodes)
    elif isinstance(value, list):
        for child in value:
            _count_extension(child, depth=depth + 1, nodes=nodes)
    elif value is not None and not isinstance(value, (bool, int, float, str)):
        raise ValueError("extension values must be JSON-compatible")
    elif isinstance(value, float) and not math.isfinite(value):
        raise ValueError("extension numbers must be finite")
