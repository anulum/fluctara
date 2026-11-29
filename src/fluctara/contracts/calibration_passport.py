# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Personal calibration passport contracts
"""Owner-scoped personal calibration passport with per-component provenance.

A passport gathers the measurements that personalise playback and simulation: the
individual alpha frequency, the resonance breathing rate, per-ear hearing
thresholds, the headphone channel check, a tinnitus match and a link to an
instrument-measured display profile. Every component says how it was obtained.

Two provenance values are reserved for the server, because only the server holds
the measurement behind them: ``measured_eeg`` for the alpha frequency and
``measured_hrv_sweep`` for the resonance rate. A client may carry such a component
forward unchanged from the current revision, never introduce or alter one. The
passport counts as a measured calibration (``calibrated_anchors``) only when both
of those components are present. Behavioural components (hearing, headphones,
tinnitus) are measured in the browser and are labelled as such; they never set
``calibrated_anchors``.
"""

from __future__ import annotations

import math
from datetime import datetime
from enum import StrEnum
from typing import Annotated, Literal, Self

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from fluctara.contracts.timing_qualification import (
    LOOPBACK_MAX_JITTER_MS,
    LOOPBACK_MIN_PSLR_DB,
    LOOPBACK_ROUND_TRIP_UPPER_BOUND,
    LOOPBACK_ROUND_TRIP_UPPER_BOUND_BUDGET_ID,
    LOOPBACK_ROUND_TRIP_UPPER_BOUND_MEASURE_ID,
    LOOPBACK_TIER1_MAX_ROUND_TRIP_MS,
    EvidencePhase,
    TimingQualificationReport,
    TimingResultState,
    TimingStage,
    loopback_alignment_uncertainty_ms,
    loopback_exact_setup_ref,
)
from fluctara.utc_instants import utc_instant

CALIBRATION_PASSPORT_SCHEMA_V1: Literal["fluctara.calibration-passport.v1"] = (
    "fluctara.calibration-passport.v1"
)

Identifier = Annotated[
    str,
    Field(min_length=1, max_length=96, pattern=r"^[a-z0-9][a-z0-9._:/+-]*$"),
]
Digest = Annotated[str, Field(pattern=r"^[0-9a-f]{64}$")]
AudioFrequencyHz = Annotated[float, Field(ge=125.0, le=16_000.0, allow_inf_nan=False)]
LevelDbfs = Annotated[float, Field(ge=-120.0, le=0.0, allow_inf_nan=False)]


class FrozenModel(BaseModel):
    """Closed immutable base for the calibration passport contracts."""

    model_config = ConfigDict(extra="forbid", frozen=True)


class IafProvenance(StrEnum):
    """How an individual alpha frequency was obtained."""

    MEASURED_EEG = "measured_eeg"
    POPULATION_ESTIMATE = "population_estimate"
    USER_ENTERED = "user_entered"


class BreathResonanceProvenance(StrEnum):
    """How a resonance breathing rate was obtained."""

    MEASURED_HRV_SWEEP = "measured_hrv_sweep"
    USER_ENTERED = "user_entered"


class TinnitusProvenance(StrEnum):
    """How a tinnitus frequency was obtained."""

    BEHAVIORAL_MATCH = "behavioral_match"
    USER_ENTERED = "user_entered"


class AudioLoopbackProbeKind(StrEnum):
    """Stimulus family used for guided acoustic round-trip loopback qualification."""

    GOLAY_PAIR_2048 = "golay_pair_2048"
    MLS_2047 = "mls_2047"


class AudioLoopbackRefusalReason(StrEnum):
    """Conservative upper-bound admission verdict for an acoustic loopback measurement."""

    NONE = "none"
    INSUFFICIENT_SNR = "insufficient_snr"
    ROUND_TRIP_EXCEEDED_40MS = "round_trip_exceeded_40ms"
    EXCESSIVE_JITTER = "excessive_jitter"


#: Provenance values only the server writes, from measurement records it holds.
SERVER_ONLY_PROVENANCE: frozenset[str] = frozenset(
    {IafProvenance.MEASURED_EEG.value, BreathResonanceProvenance.MEASURED_HRV_SWEEP.value}
)


class _Component(FrozenModel):
    """Fields every passport component carries."""

    measured_at: datetime
    source_record_id: Identifier | None = None

    @field_validator("measured_at")
    @classmethod
    def utc_measurement(cls, value: datetime) -> datetime:
        """Normalise the measurement instant to UTC and refuse a naive one."""

        return utc_instant(value, "calibration measurement times require a UTC offset")


class IafComponent(_Component):
    """Individual alpha frequency and how it was obtained."""

    iaf_hz: Annotated[float, Field(ge=6.0, le=14.0, allow_inf_nan=False)]
    confidence: Annotated[float, Field(ge=0.0, le=1.0, allow_inf_nan=False)] | None = None
    provenance: IafProvenance


class BreathResonanceComponent(_Component):
    """Resonance breathing rate and how it was obtained."""

    frequency_hz: Annotated[float, Field(ge=0.04, le=0.15, allow_inf_nan=False)]
    provenance: BreathResonanceProvenance


class HearingThreshold(FrozenModel):
    """One ear's quietest audible level of one pure tone on this output device."""

    ear: Literal["left", "right"]
    frequency_hz: AudioFrequencyHz
    threshold_dbfs: LevelDbfs


class HearingComponent(_Component):
    """Per-ear pure-tone thresholds from an in-browser staircase on one output device."""

    output_device_label: Annotated[str, Field(min_length=1, max_length=64)]
    output_sink_id: Annotated[str | None, Field(default=None, min_length=1, max_length=128)] = None
    thresholds: Annotated[list[HearingThreshold], Field(min_length=1, max_length=32)]
    provenance: Literal["behavioral_psychophysics"] = "behavioral_psychophysics"

    @model_validator(mode="after")
    def unique_tones(self) -> Self:
        """Allow one threshold per ear and frequency."""

        keys = [(row.ear, row.frequency_hz) for row in self.thresholds]
        if len(set(keys)) != len(keys):
            raise ValueError("hearing thresholds repeat an ear and frequency")
        return self


class HeadphoneCheckComponent(_Component):
    """Outcome of the left, right and phase listening checks."""

    left_channel_heard: bool
    right_channel_heard: bool
    phase_check_passed: bool
    mono_downmix_detected: bool
    provenance: Literal["behavioral_check"] = "behavioral_check"


class TinnitusComponent(_Component):
    """A matched tinnitus pitch and, optionally, its matched loudness."""

    matched_frequency_hz: AudioFrequencyHz
    loudness_dbfs: LevelDbfs | None = None
    provenance: TinnitusProvenance


class DisplayComponent(_Component):
    """Link to an instrument-measured display profile of the same account."""

    visual_calibration_profile_id: Identifier
    provenance: Literal["instrument_measured"] = "instrument_measured"


class AudioLoopbackComponent(_Component):
    """User-attested acoustic round-trip loopback check as a conservative upper bound.

    Records combined output + input round-trip latency bound to an output device label,
    sample rate, and digest-verified ``EvidencePhase.LOOPBACK`` timing qualification report.
    Client-executed loopback checks are user-attested and never claim hardware cryptographic
    attestation or set ``calibrated_anchors``.
    """

    output_device_label: Annotated[str, Field(min_length=1, max_length=64)]
    output_sink_id: Annotated[str | None, Field(default=None, min_length=1, max_length=128)] = None
    sample_rate_hz: Annotated[int, Field(ge=16_000, le=192_000)]
    probe_kind: AudioLoopbackProbeKind = AudioLoopbackProbeKind.GOLAY_PAIR_2048
    qualification_kind: Literal["loopback_round_trip_upper_bound"] = LOOPBACK_ROUND_TRIP_UPPER_BOUND
    round_trip_latency_ms: Annotated[float, Field(ge=0.0, le=500.0, allow_inf_nan=False)]
    max_round_trip_latency_ms: Annotated[float, Field(ge=0.0, le=500.0, allow_inf_nan=False)]
    jitter_ms: Annotated[float, Field(ge=0.0, le=200.0, allow_inf_nan=False)]
    peak_to_sidelobe_db: Annotated[float, Field(ge=0.0, le=140.0, allow_inf_nan=False)]
    repeats: Annotated[int, Field(ge=1, le=5)]
    upper_bound_admitted: bool
    refusal_reason: AudioLoopbackRefusalReason
    timing_report: TimingQualificationReport
    provenance: Literal["user_attested_loopback"] = "user_attested_loopback"

    @field_validator("output_sink_id", mode="before")
    @classmethod
    def _strip_output_sink_id(cls, value: object) -> object:
        if isinstance(value, str):
            stripped = value.strip()
            if not stripped:
                raise ValueError("audio loopback output_sink_id must be non-empty when supplied")
            return stripped
        return value

    @model_validator(mode="after")
    def verify_conservative_upper_bound(self) -> Self:
        """Enforce strict consistency between measured loopback metrics and the timing report."""

        if not self.output_device_label.strip():
            raise ValueError("audio loopback output_device_label must be non-empty")
        if self.output_sink_id is not None and not self.output_sink_id.strip():
            raise ValueError("audio loopback output_sink_id must be non-empty when supplied")
        if self.max_round_trip_latency_ms + 1e-9 < self.round_trip_latency_ms:
            raise ValueError(
                "audio loopback max_round_trip_latency_ms cannot be below median latency"
            )
        report = self.timing_report
        if report.phase is not EvidencePhase.LOOPBACK:
            raise ValueError("audio loopback timing_report must use EvidencePhase.LOOPBACK")
        if report.budget.budget_id != LOOPBACK_ROUND_TRIP_UPPER_BOUND_BUDGET_ID:
            raise ValueError("audio loopback timing_report budget_id is invalid")
        if report.measure_qualification_id != LOOPBACK_ROUND_TRIP_UPPER_BOUND_MEASURE_ID:
            raise ValueError("audio loopback timing_report measure_qualification_id is invalid")
        if report.trace_count != self.repeats:
            raise ValueError("audio loopback timing_report trace_count must equal repeats")
        expected_setup = loopback_exact_setup_ref(
            self.output_device_label, self.sample_rate_hz, self.probe_kind.value
        )
        if report.exact_setup_ref != expected_setup:
            raise ValueError("audio loopback timing_report exact_setup_ref does not match setup")

        actuator = next(item for item in report.stages if item.stage is TimingStage.ACTUATOR)
        if self.peak_to_sidelobe_db < LOOPBACK_MIN_PSLR_DB:
            expected_admitted = False
            expected_reason = AudioLoopbackRefusalReason.INSUFFICIENT_SNR
            if actuator.measured_count != 0 or actuator.state is TimingResultState.WITHIN_BUDGET:
                raise ValueError(
                    "low-SNR loopback timing_report cannot claim measured actuator latency"
                )
        elif (
            self.round_trip_latency_ms + loopback_alignment_uncertainty_ms(self.sample_rate_hz)
            >= LOOPBACK_TIER1_MAX_ROUND_TRIP_MS
            or self.max_round_trip_latency_ms
            + loopback_alignment_uncertainty_ms(self.sample_rate_hz)
            >= LOOPBACK_TIER1_MAX_ROUND_TRIP_MS
        ):
            expected_admitted = False
            expected_reason = AudioLoopbackRefusalReason.ROUND_TRIP_EXCEEDED_40MS
            if actuator.state is not TimingResultState.EXCEEDS_BUDGET:
                raise ValueError("over-40ms loopback timing_report must report exceeds_budget")
        elif self.jitter_ms > LOOPBACK_MAX_JITTER_MS:
            expected_admitted = False
            expected_reason = AudioLoopbackRefusalReason.EXCESSIVE_JITTER
            if actuator.state is not TimingResultState.EXCEEDS_BUDGET:
                raise ValueError("high-jitter loopback timing_report must report exceeds_budget")
        else:
            expected_admitted = True
            expected_reason = AudioLoopbackRefusalReason.NONE
            if actuator.state is not TimingResultState.WITHIN_BUDGET:
                raise ValueError("admitted loopback timing_report must report within_budget")
            expected_max_ns = math.ceil(
                (
                    self.max_round_trip_latency_ms
                    + loopback_alignment_uncertainty_ms(self.sample_rate_hz)
                )
                * 1_000_000.0
            )
            if (
                actuator.maximum_latency_ns is None
                or abs(actuator.maximum_latency_ns - expected_max_ns) > 1_000
            ):
                raise ValueError(
                    "admitted loopback timing_report maximum_latency_ns disagrees with measurement"
                )

        if self.upper_bound_admitted is not expected_admitted:
            raise ValueError(
                "audio loopback upper_bound_admitted contradicts conservative threshold checks"
            )
        if self.refusal_reason is not expected_reason:
            raise ValueError(
                "audio loopback refusal_reason contradicts conservative threshold checks"
            )
        return self


class CalibrationComponents(FrozenModel):
    """Every optional component of a passport revision."""

    iaf: IafComponent | None = None
    breath_resonance: BreathResonanceComponent | None = None
    hearing: HearingComponent | None = None
    headphones: HeadphoneCheckComponent | None = None
    tinnitus: TinnitusComponent | None = None
    display: DisplayComponent | None = None
    audio_loopback: AudioLoopbackComponent | None = None

    def server_only(self) -> dict[str, BaseModel]:
        """Return the components whose provenance only the server may write."""

        found: dict[str, BaseModel] = {}
        if self.iaf is not None and self.iaf.provenance.value in SERVER_ONLY_PROVENANCE:
            found["iaf"] = self.iaf
        breath = self.breath_resonance
        if breath is not None and breath.provenance.value in SERVER_ONLY_PROVENANCE:
            found["breath_resonance"] = breath
        return found


class CalibrationPassportInput(FrozenModel):
    """A complete new passport revision submitted by its owner.

    ``expected_revision`` is the revision the client read (0 for the first one); a
    stale value is refused. A repeated ``idempotency_key`` replays its first result.
    """

    idempotency_key: Identifier
    expected_revision: Annotated[int, Field(ge=0)]
    components: CalibrationComponents


class CalibrationPassport(FrozenModel):
    """One stored passport revision."""

    schema_id: Literal["fluctara.calibration-passport.v1"] = Field(
        default=CALIBRATION_PASSPORT_SCHEMA_V1, alias="schema"
    )
    revision: Annotated[int, Field(ge=1)]
    passport_sha256: Digest
    recorded_at: datetime
    components: CalibrationComponents
    calibrated_anchors: bool

    model_config = ConfigDict(extra="forbid", frozen=True, populate_by_name=True)

    @field_validator("recorded_at")
    @classmethod
    def utc_record(cls, value: datetime) -> datetime:
        """Normalise the recording instant to UTC."""

        return utc_instant(value, "passport recording time requires a UTC offset")


class CalibrationPassportView(FrozenModel):
    """The account's current passport, or ``None`` before its first revision."""

    passport: CalibrationPassport | None


def measured_anchors(components: CalibrationComponents) -> bool:
    """Return whether both server-measured anchors are present.

    Parameters
    ----------
    components:
        The components of one passport revision.

    Returns
    -------
    bool
        ``True`` only when the alpha frequency is ``measured_eeg`` and the resonance
        rate is ``measured_hrv_sweep``.
    """

    return (
        components.iaf is not None
        and components.iaf.provenance is IafProvenance.MEASURED_EEG
        and components.breath_resonance is not None
        and components.breath_resonance.provenance is BreathResonanceProvenance.MEASURED_HRV_SWEEP
    )


__all__ = [
    "CALIBRATION_PASSPORT_SCHEMA_V1",
    "SERVER_ONLY_PROVENANCE",
    "AudioLoopbackComponent",
    "AudioLoopbackProbeKind",
    "AudioLoopbackRefusalReason",
    "BreathResonanceComponent",
    "BreathResonanceProvenance",
    "CalibrationComponents",
    "CalibrationPassport",
    "CalibrationPassportInput",
    "CalibrationPassportView",
    "DisplayComponent",
    "HeadphoneCheckComponent",
    "HearingComponent",
    "HearingThreshold",
    "IafComponent",
    "IafProvenance",
    "TinnitusComponent",
    "TinnitusProvenance",
    "measured_anchors",
]
