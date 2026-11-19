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

from datetime import datetime
from enum import StrEnum
from typing import Annotated, Literal, Self

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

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


class CalibrationComponents(FrozenModel):
    """Every optional component of a passport revision."""

    iaf: IafComponent | None = None
    breath_resonance: BreathResonanceComponent | None = None
    hearing: HearingComponent | None = None
    headphones: HeadphoneCheckComponent | None = None
    tinnitus: TinnitusComponent | None = None
    display: DisplayComponent | None = None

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
