# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Consumer Output Compatibility Contracts
"""Closed contracts for runtime audio-output adaptation and voluntary evidence."""

from __future__ import annotations

import math
from enum import StrEnum
from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator

PROFILE_SCHEMA_V1 = "fluctara.consumer-output-profile.v1"
FEEDBACK_SCHEMA_V1 = "fluctara.consumer-output-feedback.v1"

Identifier = Annotated[
    str,
    Field(min_length=1, max_length=128, pattern=r"^[A-Za-z0-9][A-Za-z0-9._:+/-]*$"),
]
Digest = Annotated[str, Field(pattern=r"^[a-f0-9]{64}$")]
WireTimestamp = Annotated[int, Field(ge=0, le=18_446_744_073_709_551_615)]


class StrictModel(BaseModel):
    """Reject unknown fields at the versioned API boundary."""

    model_config = ConfigDict(extra="forbid")


class OutputRouteKind(StrEnum):
    """Broad route class; compatibility never depends on a model allowlist."""

    HEADPHONES = "headphones"
    SPEAKERS = "speakers"
    BLUETOOTH = "bluetooth"
    DAC = "dac"
    BROWSER = "browser"
    OTHER = "other"
    UNKNOWN = "unknown"


class ObservationAuthority(StrEnum):
    """Source and confidence boundary for a reported route class."""

    MEASURED = "measured"
    PLATFORM_REPORTED = "platform_reported"
    USER_REPORTED = "user_reported"
    UNAVAILABLE = "unavailable"


class PermissionState(StrEnum):
    """Browser output-enumeration permission state."""

    GRANTED = "granted"
    DENIED = "denied"
    PROMPT_REQUIRED = "prompt_required"
    UNAVAILABLE = "unavailable"


class RouteState(StrEnum):
    """Observed availability of the output route."""

    ACTIVE = "active"
    DISCONNECTED = "disconnected"
    UNKNOWN = "unknown"


class AdaptationState(StrEnum):
    """Safety state derived from current observations."""

    ADAPTED = "adapted"
    CONSERVATIVE = "conservative"
    BLOCKED = "blocked"


class FeedbackOutcome(StrEnum):
    """User-observed compatibility result, including adverse outcomes."""

    COMPATIBLE = "compatible"
    DEGRADED = "degraded"
    INCOMPATIBLE = "incompatible"
    ADVERSE = "adverse"
    UNKNOWN = "unknown"


class FeedbackStage(StrEnum):
    """Stage at which a user observed the result."""

    DISCOVERY = "discovery"
    RENDER = "render"
    PLAYBACK = "playback"
    ROUTE_CHANGE = "route_change"


class ConsumerOutputObservation(StrictModel):
    """Privacy-minimised facts observed from a current consumer output route."""

    observation_id: Identifier
    route_fingerprint: Digest
    build_id: Identifier
    observed_at_ms: WireTimestamp
    route_state: RouteState
    permission: PermissionState
    route_kind: OutputRouteKind = OutputRouteKind.UNKNOWN
    route_kind_authority: ObservationAuthority = ObservationAuthority.UNAVAILABLE
    sample_rate_hz: float | None = Field(default=None, ge=0, le=1_000_000)
    max_channel_count: int | None = Field(default=None, ge=0, le=4096)
    output_latency_s: float | None = Field(default=None, ge=0, le=3600)
    platform_family: str | None = Field(default=None, min_length=1, max_length=64)
    browser_family: str | None = Field(default=None, min_length=1, max_length=64)

    @field_validator("sample_rate_hz", "output_latency_s")
    @classmethod
    def finite_numbers(cls, value: float | None) -> float | None:
        """Reject NaN and infinities while allowing implausible finite evidence."""

        if value is not None and not math.isfinite(value):
            raise ValueError("observed number must be finite")
        return value


class ConsumerOutputProfile(StrictModel):
    """Versioned, bounded adaptation derived from one exact observation."""

    schema_version: Literal["fluctara.consumer-output-profile.v1"] = (
        "fluctara.consumer-output-profile.v1"
    )
    profile_id: Identifier
    revision: int = Field(ge=1)
    observation: ConsumerOutputObservation
    adaptation_state: AdaptationState
    playback_allowed: bool
    binaural_eligible: bool
    render_sample_rate_hz: int | None
    render_bit_depth: Literal[16, 24, 32] | None
    render_channel_count: Literal[1, 2] | None
    reason_codes: tuple[Identifier, ...] = Field(min_length=1, max_length=16)
    retest_after_ms: WireTimestamp
    physical_output_unverified: Literal[True] = True
    user_amplification_uncontrolled: Literal[True] = True


class ConsumerOutputFeedbackInput(StrictModel):
    """Voluntary report tied to an exact build and capability revision."""

    schema_version: Literal["fluctara.consumer-output-feedback.v1"] = (
        "fluctara.consumer-output-feedback.v1"
    )
    idempotency_key: Identifier
    profile_id: Identifier
    profile_revision: int = Field(ge=1)
    build_id: Identifier
    tested_at_ms: WireTimestamp
    outcome: FeedbackOutcome
    stage: FeedbackStage
    voluntary_consent: Literal[True]
    summary: str | None = Field(default=None, min_length=1, max_length=1000)


class ConsumerOutputFeedbackCorrection(StrictModel):
    """Optimistic, idempotent correction that retains the prior revision."""

    idempotency_key: Identifier
    expected_revision: int = Field(ge=1)
    replacement: ConsumerOutputFeedbackInput


class ConsumerOutputFeedbackRevision(StrictModel):
    """One retained user-controlled feedback revision."""

    revision: int = Field(ge=1)
    corrected_at_ms: WireTimestamp
    feedback: ConsumerOutputFeedbackInput


class ConsumerOutputFeedback(StrictModel):
    """Owner-visible feedback projection with its full correction history."""

    feedback_id: Identifier
    current_revision: int = Field(ge=1)
    revisions: tuple[ConsumerOutputFeedbackRevision, ...] = Field(min_length=1)


class ConsumerOutputFeedbackDelete(StrictModel):
    """Idempotent deletion request for one current feedback revision."""

    idempotency_key: Identifier
    expected_revision: int = Field(ge=1)


class ConsumerOutputFeedbackDeletion(StrictModel):
    """Value-free deletion evidence; report content is not retained."""

    feedback_id: Identifier
    deleted: Literal[True] = True
    deleted_revision: int = Field(ge=1)
    deleted_at_ms: WireTimestamp
