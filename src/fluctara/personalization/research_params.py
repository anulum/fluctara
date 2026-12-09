# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Research Params
"""Evidence-validated frequency parameters and preset definitions."""

from __future__ import annotations

import math
from dataclasses import dataclass
from enum import StrEnum


class EvidenceLevel(StrEnum):
    """Strength of the published evidence behind a parameter or preset."""

    STRONG = "strong"
    MODERATE = "moderate"
    LOW_MODERATE = "low-moderate"
    EMERGING = "emerging"
    EXPERIMENTAL = "experimental"


class BrainwaveBand(StrEnum):
    """EEG frequency bands a preset targets."""

    DELTA = "delta"
    THETA = "theta"
    ALPHA = "alpha"
    BETA = "beta"
    GAMMA = "gamma"


# Licklider 1950 + parametric studies 2024-2025
CARRIER_OPTIMAL = 300.0
CARRIER_GAMMA = 340.0
CARRIER_THETA = 250.0
CARRIER_RANGE = (200.0, 500.0)
CARRIER_ABS_MIN = 100.0
CARRIER_ABS_MAX = 1000.0

# Meta-analysis 2019 + RCT data 2024-2025
SESSION_MIN_EFFECTIVE = 10.0
SESSION_OPTIMAL_MIN = 15.0
SESSION_OPTIMAL_MAX = 30.0
SESSION_STANDARD = 30.0
SESSION_EXTENDED = 60.0
SESSION_MAXIMUM = 120.0
DAILY_MAXIMUM = 180.0

# Beat perception limits
#: The lowest beat the generators render (``beat_hz`` ``ge=0.1`` in ``api/v1/audio.py``); below it
#: a binaural pair is a pure carrier with no perceptible beat.
BEAT_MIN = 0.1
BEAT_MAX_PERCEPTUAL = 30.0
BEAT_MAX_ABSOLUTE = 40.0

# Amplitude and SPL safety
AMPLITUDE_RECOMMENDED = 0.7
AMPLITUDE_MIN = 0.1
AMPLITUDE_MAX = 0.9
SPL_RECOMMENDED_DB = 70
SPL_MAX_DB = 85

# Habituation prevention (2024-2025 research)
HABITUATION_ONSET_MIN = 20.0
FREQUENCY_DRIFT_PCT = 3.0
DRIFT_CYCLE_SEC = 120.0
BREAK_RECOMMENDED_MIN = 30.0

# Brainwave band ranges (Hz)
BAND_RANGES: dict[str, tuple[float, float]] = {
    "delta": (0.5, 4.0),
    "theta": (4.0, 8.0),
    "alpha": (8.0, 12.0),
    "beta": (12.0, 30.0),
    "gamma": (30.0, 40.0),
}

# Noise type recommendations by target band
NOISE_BY_BAND: dict[str, str] = {
    "delta": "brown",
    "theta": "brown",
    "alpha": "pink",
    "beta": "white",
    "gamma": "white",
}


@dataclass(frozen=True)
class ResearchParams:
    """Parameters for one evidence-based preset."""

    name: str
    beat_hz: float
    carrier_hz: float
    duration_min: float
    band: BrainwaveBand
    evidence: EvidenceLevel
    description: str
    contraindication_check: bool = False
    noise_type: str | None = None
    noise_ratio: float = 0.3
    references: tuple[str, ...] = ()


EVIDENCE_PRESETS: dict[str, ResearchParams] = {
    "perioperative_anxiety": ResearchParams(
        name="Perioperative Anxiety",
        beat_hz=10.0,
        carrier_hz=300.0,
        duration_min=30.0,
        band=BrainwaveBand.ALPHA,
        evidence=EvidenceLevel.STRONG,
        description="Alpha entrainment for surgical anxiety reduction",
        references=("15 RCTs, >1000 patients, consistent anxiolytic effect",),
    ),
    "sleep_induction": ResearchParams(
        name="Sleep Induction",
        beat_hz=2.0,
        carrier_hz=300.0,
        duration_min=20.0,
        band=BrainwaveBand.DELTA,
        evidence=EvidenceLevel.MODERATE,
        noise_type="brown",
        description="Delta entrainment for sleep onset",
    ),
    "deep_sleep": ResearchParams(
        name="Deep Sleep",
        beat_hz=0.25,
        carrier_hz=300.0,
        duration_min=20.0,
        band=BrainwaveBand.DELTA,
        evidence=EvidenceLevel.MODERATE,
        noise_type="brown",
        description="Sub-delta for slow-wave sleep enhancement",
        references=("Scientific Reports 2024",),
    ),
    "meditation": ResearchParams(
        name="Meditation Facilitation",
        beat_hz=6.0,
        carrier_hz=250.0,
        duration_min=20.0,
        band=BrainwaveBand.THETA,
        evidence=EvidenceLevel.MODERATE,
        description="Theta entrainment for meditative states",
    ),
    "dental_anxiety": ResearchParams(
        name="Dental Anxiety",
        beat_hz=10.0,
        carrier_hz=300.0,
        duration_min=15.0,
        band=BrainwaveBand.ALPHA,
        evidence=EvidenceLevel.STRONG,
        description="Alpha entrainment during dental procedures",
    ),
    "focus_attention": ResearchParams(
        name="Focus & Attention",
        beat_hz=14.0,
        carrier_hz=300.0,
        duration_min=25.0,
        band=BrainwaveBand.BETA,
        evidence=EvidenceLevel.LOW_MODERATE,
        description="Beta entrainment for sustained attention",
    ),
    "genus_cognitive": ResearchParams(
        name="GENUS Cognitive",
        beat_hz=40.0,
        carrier_hz=340.0,
        duration_min=60.0,
        band=BrainwaveBand.GAMMA,
        evidence=EvidenceLevel.EMERGING,
        contraindication_check=True,
        description="40Hz gamma protocol for cognitive maintenance",
        references=("MIT Phase 2A trial",),
    ),
    "pain_management": ResearchParams(
        name="Pain Management",
        beat_hz=10.0,
        carrier_hz=300.0,
        duration_min=30.0,
        band=BrainwaveBand.ALPHA,
        evidence=EvidenceLevel.MODERATE,
        description="Alpha entrainment for chronic pain and fibromyalgia",
    ),
    "hrv_coherence": ResearchParams(
        name="HRV Coherence",
        beat_hz=6.0,
        carrier_hz=250.0,
        duration_min=20.0,
        band=BrainwaveBand.THETA,
        evidence=EvidenceLevel.MODERATE,
        description="Theta entrainment for autonomic regulation",
    ),
    "creativity": ResearchParams(
        name="Creativity Boost",
        beat_hz=7.0,
        carrier_hz=300.0,
        duration_min=25.0,
        band=BrainwaveBand.THETA,
        evidence=EvidenceLevel.LOW_MODERATE,
        description="Theta-alpha border for divergent thinking",
    ),
}


# Contraindication framework
ABSOLUTE_CONTRAINDICATIONS = {
    "active_seizure_disorder": "All modalities — absolute contraindication",
    "cardiac_pacemaker": "All modalities — unknown interference risk",
}

RELATIVE_CONTRAINDICATIONS = {
    "epilepsy_non_photosensitive": "Audiovisual only — audio-only may be safe with supervision",
    "psychiatric_disorder": "All — medical supervision recommended",
    "pregnancy": "All — limited safety data",
    "age_under_12": "All — parental supervision required",
    "head_injury_recent": "All — medical clearance needed (within 6 months)",
}


def select_optimal_carrier(beat_hz: float) -> float:
    """Return the carrier frequency for a beat of ``beat_hz``.

    Beats above 25 Hz get the gamma carrier (340 Hz), and beats from 4 Hz up to 8 Hz get the theta
    carrier (250 Hz). All others get the 300 Hz default.
    """
    if beat_hz > 25.0:
        return CARRIER_GAMMA
    if beat_hz < 4.0:
        return CARRIER_OPTIMAL
    if beat_hz < 8.0:
        return CARRIER_THETA
    return CARRIER_OPTIMAL


def validate_carrier_beat(carrier_hz: float, beat_hz: float) -> tuple[bool, list[str]]:
    """Check a carrier and beat pair against the recorded limits; return ``(ok, warnings)``.

    A warning is raised for a carrier outside 100 to 1000 Hz or outside the 200 to 500 Hz optimal
    range, for a beat below :data:`BEAT_MIN` (the generators' lowest beat), and for a beat above
    the 30 Hz perceptual or 40 Hz absolute limit. A non-finite frequency is refused outright.
    ``ok`` is true only when there is no warning.
    """
    if not (math.isfinite(carrier_hz) and math.isfinite(beat_hz)):
        return False, ["Carrier and beat must be finite frequencies"]
    warnings: list[str] = []
    if carrier_hz < CARRIER_ABS_MIN:
        warnings.append(f"Carrier {carrier_hz} Hz below minimum {CARRIER_ABS_MIN}")
    if carrier_hz > CARRIER_ABS_MAX:
        warnings.append(f"Carrier {carrier_hz} Hz above maximum {CARRIER_ABS_MAX}")
    if beat_hz < BEAT_MIN:
        warnings.append(
            f"Beat {beat_hz} Hz below the {BEAT_MIN} Hz minimum: a pure carrier with no beat"
        )
    if beat_hz > BEAT_MAX_ABSOLUTE:
        warnings.append(f"Beat {beat_hz} Hz exceeds absolute max {BEAT_MAX_ABSOLUTE}")
    if beat_hz > BEAT_MAX_PERCEPTUAL:
        warnings.append(f"Beat {beat_hz} Hz above perceptual limit {BEAT_MAX_PERCEPTUAL}")
    if not (CARRIER_RANGE[0] <= carrier_hz <= CARRIER_RANGE[1]):
        warnings.append(f"Carrier {carrier_hz} Hz outside optimal range {CARRIER_RANGE}")
    return len(warnings) == 0, warnings


def check_contraindications(
    conditions: dict[str, bool],
) -> tuple[bool, list[str]]:
    """Screen self-reported ``conditions``; return ``(safe, warnings)``.

    The first absolute contraindication present returns ``False`` with that warning alone. Otherwise
    each relative contraindication present adds a warning, and the result stays safe.
    """
    warnings: list[str] = []
    for key, msg in ABSOLUTE_CONTRAINDICATIONS.items():
        if conditions.get(key, False):
            return False, [f"ABSOLUTE: {msg}"]
    for key, msg in RELATIVE_CONTRAINDICATIONS.items():
        if conditions.get(key, False):
            warnings.append(f"RELATIVE: {msg}")
    return True, warnings
