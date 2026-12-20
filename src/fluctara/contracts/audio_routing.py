# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Multichannel Audio Routing Contracts
"""Closed plans and receipts for measured multichannel audio routes."""

from __future__ import annotations

import hashlib
import json
import math
from datetime import UTC, datetime
from enum import StrEnum
from typing import Annotated, Literal, Self

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

AUDIO_ROUTING_PLAN_SCHEMA_V1 = "fluctara.audio-routing-plan.v1"
AUDIO_ROUTING_RECEIPT_SCHEMA_V1 = "fluctara.audio-routing-receipt.v1"
AUDIO_ROUTING_ENVELOPE_SCHEMA_V1 = "fluctara.audio-routing-envelope.v1"
MAX_WIRE_INTEGER = 9_007_199_254_740_991

Identifier = Annotated[
    str,
    Field(min_length=1, max_length=128, pattern=r"^[a-z0-9][a-z0-9._:+/-]*$"),
]
Digest = Annotated[str, Field(pattern=r"^[0-9a-f]{64}$")]
ChannelIndex = Annotated[int, Field(ge=0, le=255)]
WireInteger = Annotated[int, Field(ge=0, le=MAX_WIRE_INTEGER)]
CaptureGain = Annotated[float, Field(ge=-320.0, le=120.0)]


class FrozenModel(BaseModel):
    """Closed immutable audio-routing record."""

    model_config = ConfigDict(extra="forbid", frozen=True)


class RoutingMode(StrEnum):
    """Whether a route requires sole device custody or permits other streams."""

    EXCLUSIVE = "exclusive"
    SHARED = "shared"


class DownmixMode(StrEnum):
    """Policy for a source whose channel count differs from the measured route."""

    REJECT = "reject"
    EXPLICIT_MATRIX = "explicit_matrix"


class FallbackMode(StrEnum):
    """Fail-closed response when the measured route is unavailable."""

    STOP_AND_REPORT = "stop_and_report"
    EXPLICIT_STEREO_ROUTE = "explicit_stereo_route"


class MeasurementAuthority(StrEnum):
    """Evidence boundary represented by a routing receipt."""

    DIGITAL_LOOPBACK = "digital_loopback"
    ACOUSTIC_MICROPHONE = "acoustic_microphone"


class CheckState(StrEnum):
    """Outcome of one independently visible routing check."""

    PASSED = "passed"
    FAILED = "failed"


class RouteExpectation(FrozenModel):
    """Expected identity of one physical playback-to-capture route."""

    output_channel: ChannelIndex
    capture_channel: ChannelIndex
    physical_output_id: Identifier
    physical_capture_id: Identifier


class DownmixPolicy(FrozenModel):
    """Explicit source-to-output mixing policy; implicit remixing is forbidden."""

    mode: DownmixMode = DownmixMode.REJECT
    source_channels: int = Field(default=0, ge=0, le=256)
    output_channels: int = Field(default=0, ge=0, le=256)
    matrix: tuple[tuple[float, ...], ...] = Field(default=(), max_length=256)

    @field_validator("matrix")
    @classmethod
    def finite_matrix(
        cls,
        matrix: tuple[tuple[float, ...], ...],
    ) -> tuple[tuple[float, ...], ...]:
        """Reject non-finite coefficients and rows that can add digital gain."""
        for row in matrix:
            if any(not math.isfinite(value) or abs(value) > 1.0 for value in row):
                raise ValueError("downmix coefficients must be finite values in [-1, 1]")
            if sum(abs(value) for value in row) > 1.0 + 1.0e-12:
                raise ValueError("downmix rows must not add digital gain")
        return matrix

    @model_validator(mode="after")
    def dimensions_match_mode(self) -> Self:
        """Require a complete matrix only when explicit downmixing is selected."""
        if self.mode is DownmixMode.REJECT:
            if self.source_channels or self.output_channels or self.matrix:
                raise ValueError("reject downmix policy cannot contain a matrix")
            return self
        if self.source_channels < 1 or self.output_channels < 1:
            raise ValueError("explicit downmix requires positive channel counts")
        if len(self.matrix) != self.output_channels or any(
            len(row) != self.source_channels for row in self.matrix
        ):
            raise ValueError("downmix matrix dimensions do not match channel counts")
        return self


class RoutingThresholds(FrozenModel):
    """Prespecified digital transfer bounds for one exact setup."""

    maximum_round_trip_latency_ms: float = Field(gt=0.0, le=5_000.0)
    maximum_channel_skew_ms: float = Field(ge=0.0, le=1_000.0)
    maximum_gain_spread_db: float = Field(ge=0.0, le=120.0)
    minimum_route_gain_db: float = Field(ge=-160.0, le=0.0)
    minimum_route_snr_db: float = Field(ge=0.0, le=200.0)
    minimum_crosstalk_rejection_db: float = Field(ge=0.0, le=200.0)
    minimum_headroom_db: float = Field(ge=0.0, le=120.0)


class AudioRoutingPlan(FrozenModel):
    """Operator-approved plan for one bounded physical routing measurement."""

    schema_version: Literal["fluctara.audio-routing-plan.v1"]
    plan_id: Identifier
    setup_id: Identifier
    playback_node: str = Field(min_length=1, max_length=512)
    capture_node: str = Field(min_length=1, max_length=512)
    sample_rate: int = Field(ge=8_000, le=384_000)
    playback_channels: int = Field(ge=2, le=256)
    capture_channels: int = Field(ge=2, le=256)
    routes: tuple[RouteExpectation, ...] = Field(min_length=2, max_length=8)
    mode: RoutingMode
    measurement_authority: MeasurementAuthority
    probe_level_dbfs: float = Field(ge=-80.0, le=-12.0)
    probe_frames: int = Field(ge=1_024, le=192_000)
    gap_frames: int = Field(ge=256, le=192_000)
    pre_roll_frames: int = Field(ge=1_024, le=384_000)
    tail_frames: int = Field(ge=1_024, le=384_000)
    launch_uncertainty_frames: int = Field(ge=0, le=192_000)
    thresholds: RoutingThresholds
    downmix: DownmixPolicy = DownmixPolicy()
    fallback: FallbackMode = FallbackMode.STOP_AND_REPORT
    fallback_calibration_ref: Identifier | None = None
    master_source_sha256: Digest | None = None
    retain_raw_capture: bool = False

    @model_validator(mode="after")
    def validate_route_graph(self) -> Self:
        """Require a unique 2, 4, or 8 route graph inside endpoint bounds."""
        if len(self.routes) not in {2, 4, 8}:
            raise ValueError("routing plan must measure exactly 2, 4, or 8 routes")
        latency_frames = math.ceil(
            self.thresholds.maximum_round_trip_latency_ms * self.sample_rate / 1_000.0
        )
        if self.gap_frames < self.launch_uncertainty_frames + latency_frames:
            raise ValueError("routing probe gap does not isolate the latency search windows")
        outputs = [route.output_channel for route in self.routes]
        captures = [route.capture_channel for route in self.routes]
        physical_outputs = [route.physical_output_id for route in self.routes]
        physical_captures = [route.physical_capture_id for route in self.routes]
        if len(set(outputs)) != len(outputs) or len(set(captures)) != len(captures):
            raise ValueError("route channel indices must be unique")
        if len(set(physical_outputs)) != len(physical_outputs) or len(
            set(physical_captures)
        ) != len(physical_captures):
            raise ValueError("physical route identities must be unique")
        if max(outputs) >= self.playback_channels or max(captures) >= self.capture_channels:
            raise ValueError("route channel index exceeds its endpoint channel count")
        if self.fallback is FallbackMode.EXPLICIT_STEREO_ROUTE:
            if self.fallback_calibration_ref is None:
                raise ValueError("explicit stereo fallback requires a calibration reference")
        elif self.fallback_calibration_ref is not None:
            raise ValueError("stop fallback cannot carry a calibration reference")
        return self


class AudioEndpointInventory(FrozenModel):
    """Observed PipeWire endpoint identity and exact raw audio format."""

    node_id: WireInteger
    object_serial: WireInteger
    node_name: str = Field(min_length=1, max_length=512)
    description: str = Field(min_length=1, max_length=256)
    device_identity: str = Field(min_length=1, max_length=512)
    driver: str = Field(min_length=1, max_length=128)
    sample_rate: int = Field(ge=8_000, le=384_000)
    channels: int = Field(ge=1, le=256)
    channel_positions: tuple[Identifier, ...] = Field(min_length=1, max_length=256)
    resolution_bits: int = Field(ge=1, le=64)

    @model_validator(mode="after")
    def positions_match_channels(self) -> Self:
        """Require one distinct position for every endpoint channel."""
        if len(self.channel_positions) != self.channels or len(set(self.channel_positions)) != len(
            self.channel_positions
        ):
            raise ValueError("endpoint channel positions must be unique and complete")
        return self


class AudioRoutingInventory(FrozenModel):
    """Full-duplex device observation made immediately before a probe."""

    observed_at: datetime
    playback: AudioEndpointInventory
    capture: AudioEndpointInventory
    concurrent_playback_streams: WireInteger

    @field_validator("observed_at")
    @classmethod
    def aware_timestamp(cls, value: datetime) -> datetime:
        """Normalise inventory time to UTC."""
        if value.tzinfo is None or value.utcoffset() is None:
            raise ValueError("observed_at must include a UTC offset")
        return value.astimezone(UTC)


class RouteObservation(FrozenModel):
    """Measured transfer facts for one expected output route."""

    output_channel: ChannelIndex
    expected_capture_channel: ChannelIndex
    detected_capture_channel: ChannelIndex | None
    physical_output_id: Identifier
    physical_capture_id: Identifier
    round_trip_latency_frames: int = Field(ge=-192_000, le=1_920_000)
    round_trip_latency_ms: float = Field(ge=-4_000.0, le=40_000.0)
    gain_db: float = Field(ge=-320.0, le=120.0)
    peak_dbfs: float = Field(ge=-320.0, le=12.0)
    headroom_db: float = Field(ge=-12.0, le=320.0)
    snr_db: float = Field(ge=-320.0, le=320.0)
    crosstalk_rejection_db: float = Field(ge=-320.0, le=320.0)
    capture_gain_db: tuple[CaptureGain, ...] = Field(min_length=2, max_length=256)
    dropped: bool
    swapped: bool
    clipped: bool


class RoutingCheck(FrozenModel):
    """One redacted aggregate routing verdict."""

    name: Identifier
    state: CheckState
    observed: float
    limit: float
    unit: Identifier

    @field_validator("observed", "limit")
    @classmethod
    def finite_value(cls, value: float) -> float:
        """Reject non-finite check values."""
        if not math.isfinite(value):
            raise ValueError("routing check values must be finite")
        return value


class AudioRoutingReceipt(FrozenModel):
    """Redacted evidence from one exact full-duplex physical routing probe."""

    schema_version: Literal["fluctara.audio-routing-receipt.v1"]
    plan_id: Identifier
    plan_sha256: Digest
    started_at: datetime
    completed_at: datetime
    inventory: AudioRoutingInventory
    post_run_inventory_sha256: Digest
    stimulus_sha256: Digest
    capture_sha256: Digest
    toolchain_sha256: Digest
    launch_offset_frames: int = Field(ge=0, le=1_920_000)
    routes: tuple[RouteObservation, ...] = Field(min_length=2, max_length=8)
    checks: tuple[RoutingCheck, ...] = Field(min_length=1, max_length=32)
    raw_capture_retained: bool
    downmix_applied: bool
    fallback_activated: bool
    disconnected: bool
    passed: bool
    authority: Literal[
        "measured routing only; not acoustic pressure, hearing safety, tolerability, or efficacy"
    ]

    @field_validator("started_at", "completed_at")
    @classmethod
    def aware_timestamp(cls, value: datetime) -> datetime:
        """Normalise receipt time to UTC."""
        if value.tzinfo is None or value.utcoffset() is None:
            raise ValueError("receipt timestamps must include a UTC offset")
        return value.astimezone(UTC)

    @model_validator(mode="after")
    def verdict_matches_checks(self) -> Self:
        """Prevent a passing receipt from hiding any failed safety condition."""
        if any(
            len(route.capture_gain_db) != self.inventory.capture.channels for route in self.routes
        ):
            raise ValueError("routing matrix width does not match capture endpoint")
        expected = (
            not self.downmix_applied
            and not self.fallback_activated
            and not self.disconnected
            and all(check.state is CheckState.PASSED for check in self.checks)
            and all(
                not route.dropped and not route.swapped and not route.clipped
                for route in self.routes
            )
        )
        if self.passed != expected:
            raise ValueError("routing receipt verdict does not match its observations")
        return self


class AudioRoutingEnvelope(FrozenModel):
    """Digest-bound receipt envelope suitable for private evidence custody."""

    schema_version: Literal["fluctara.audio-routing-envelope.v1"]
    receipt: AudioRoutingReceipt
    receipt_sha256: Digest

    @model_validator(mode="after")
    def digest_matches_receipt(self) -> Self:
        """Reject a modified receipt or mismatched envelope digest."""
        if self.receipt_sha256 != audio_routing_digest(self.receipt):
            raise ValueError("audio routing receipt digest does not match")
        return self


def canonical_audio_routing_json(model: FrozenModel) -> str:
    """Return canonical JSON for one routing record.

    Parameters
    ----------
    model : FrozenModel
        Closed routing plan, inventory, receipt, or envelope component.

    Returns
    -------
    str
        UTF-8-compatible JSON with sorted keys and no insignificant whitespace.
    """
    return json.dumps(
        model.model_dump(mode="json"),
        sort_keys=True,
        separators=(",", ":"),
        ensure_ascii=False,
        allow_nan=False,
    )


def audio_routing_digest(model: FrozenModel) -> str:
    """Return the lowercase SHA-256 digest of a routing record.

    Parameters
    ----------
    model : FrozenModel
        Closed routing record to canonicalise and hash.

    Returns
    -------
    str
        Sixty-four-character lowercase hexadecimal digest.
    """
    return hashlib.sha256(canonical_audio_routing_json(model).encode()).hexdigest()


__all__ = [
    "AUDIO_ROUTING_ENVELOPE_SCHEMA_V1",
    "AUDIO_ROUTING_PLAN_SCHEMA_V1",
    "AUDIO_ROUTING_RECEIPT_SCHEMA_V1",
    "AudioEndpointInventory",
    "AudioRoutingEnvelope",
    "AudioRoutingInventory",
    "AudioRoutingPlan",
    "AudioRoutingReceipt",
    "CheckState",
    "DownmixMode",
    "DownmixPolicy",
    "FallbackMode",
    "MeasurementAuthority",
    "RouteExpectation",
    "RouteObservation",
    "RoutingCheck",
    "RoutingMode",
    "RoutingThresholds",
    "audio_routing_digest",
    "canonical_audio_routing_json",
]
