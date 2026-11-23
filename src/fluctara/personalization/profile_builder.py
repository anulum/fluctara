# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Resonance Profile Builder
"""Resonance profile builder: maps user profile and intent to entrainment parameters."""

from __future__ import annotations

from dataclasses import dataclass, field
from enum import StrEnum

from fluctara.personalization.research_params import (
    AMPLITUDE_MAX,
    AMPLITUDE_RECOMMENDED,
    CARRIER_OPTIMAL,
    NOISE_BY_BAND,
    SESSION_STANDARD,
    select_optimal_carrier,
)


class SessionIntent(StrEnum):
    """Supported entrainment session intents."""

    RELAXATION = "relaxation"
    FOCUS = "focus"
    MEDITATION = "meditation"
    SLEEP = "sleep"
    CREATIVITY = "creativity"
    HEALING = "healing"
    ENERGY = "energy"
    BALANCE = "balance"


class Dosha(StrEnum):
    """Ayurvedic constitutional types mapped to carrier and noise preferences."""

    VATA = "vata"
    PITTA = "pitta"
    KAPHA = "kapha"
    VATA_PITTA = "vata_pitta"
    VATA_KAPHA = "vata_kapha"
    PITTA_KAPHA = "pitta_kapha"
    TRIDOSHA = "tridosha"


class ChronoType(StrEnum):
    """Circadian chronotypes used to adjust carrier and beat parameters by hour."""

    LION = "lion"
    BEAR = "bear"
    WOLF = "wolf"
    DOLPHIN = "dolphin"


# Intent → target binaural frequency (Hz) — population default (IAF=10 Hz)
_INTENT_BEAT: dict[str, float] = {
    "relaxation": 10.0,
    "focus": 14.0,
    "meditation": 6.0,
    "sleep": 2.0,
    "creativity": 7.0,
    "healing": 7.83,
    "energy": 16.0,
    "balance": 10.0,
}

# IAF-relative multipliers (Klimesch 1999): beat_hz = IAF * factor
# Relaxation targets lower alpha; focus targets upper alpha/low beta; etc.
_IAF_RELATIVE_FACTORS: dict[str, float] = {
    "relaxation": 0.9,
    "focus": 1.2,
    "meditation": 0.7,
    "sleep": 0.25,
    "creativity": 0.7,
    "healing": 0.78,
    "energy": 1.5,
    "balance": 1.0,
}

# Intent → target brainwave band
_INTENT_BAND: dict[str, str] = {
    "relaxation": "alpha",
    "focus": "beta",
    "meditation": "theta",
    "sleep": "delta",
    "creativity": "theta",
    "healing": "theta",
    "energy": "beta",
    "balance": "alpha",
}

# Dosha → (carrier_modifier, beat_modifier, intensity, preferred_noise)
_DOSHA_MAP: dict[str, tuple[float, float, float, str]] = {
    "vata": (396.0, 0.85, 0.6, "brown"),
    "pitta": (528.0, 1.0, 0.7, "pink"),
    "kapha": (741.0, 1.15, 0.8, "white"),
    "vata_pitta": (462.0, 0.925, 0.65, "pink"),
    "vata_kapha": (568.5, 1.0, 0.7, "brown"),
    "pitta_kapha": (634.5, 1.075, 0.75, "pink"),
    "tridosha": (528.0, 1.0, 0.7, "pink"),
}

# Chronotype → (optimal_start_hour, optimal_end_hour, carrier_mod, beat_mod)
_CHRONO_MAP: dict[str, tuple[int, int, float, float]] = {
    "lion": (5, 12, 1.1, 1.2),
    "bear": (9, 21, 1.0, 1.0),
    "wolf": (18, 2, 0.95, 0.9),
    "dolphin": (10, 15, 0.9, 0.85),
}


@dataclass
class SessionPhase:
    """Single timed segment within a personalised entrainment session."""

    name: str
    duration_min: float
    carrier_hz: float
    beat_hz: float
    intensity: float = 0.7
    fade_in_s: float = 30.0
    fade_out_s: float = 30.0


@dataclass
class ResonanceProfile:
    """Output of personalization: all parameters needed to run a session."""

    user_id: str | None = None
    intent: str = "relaxation"
    carrier_hz: float = CARRIER_OPTIMAL
    beat_hz: float = 10.0
    duration_min: float = SESSION_STANDARD
    intensity: float = AMPLITUDE_RECOMMENDED
    noise_type: str | None = None
    noise_ratio: float = 0.3
    phases: list[SessionPhase] = field(default_factory=list)
    safety_notes: list[str] = field(default_factory=list)
    has_contraindications: bool = False
    max_intensity: float = AMPLITUDE_MAX
    iaf_hz: float | None = None
    calculation_notes: list[str] = field(default_factory=list)


@dataclass
class UserProfile:
    """Lightweight profile snapshot for personalization input."""

    user_id: str | None = None
    age: int | None = None
    iaf_hz: float | None = None
    chronotype: str | None = None
    dosha: str | None = None
    experience_sessions: int = 0
    meditation_years: float = 0.0
    sound_sensitivity: float = 0.0
    has_epilepsy: bool = False
    has_pacemaker: bool = False
    has_heart_condition: bool = False
    is_pregnant: bool = False
    has_psychiatric_condition: bool = False


class ResonanceProfileBuilder:
    """Maps user profile + intent → ResonanceProfile."""

    def create_profile(
        self,
        user: UserProfile,
        intent: str = "relaxation",
        duration_min: float = SESSION_STANDARD,
        current_hour: int | None = None,
    ) -> ResonanceProfile:
        """Build a safety-screened :class:`ResonanceProfile` for ``user`` and ``intent``."""
        rp = ResonanceProfile(
            user_id=user.user_id,
            intent=intent,
            duration_min=duration_min,
        )

        self._apply_intent(rp, intent)
        self._apply_iaf(rp, user)
        self._apply_dosha(rp, user)
        self._apply_chronotype(rp, user, current_hour)
        self._apply_experience(rp, user)
        self._apply_safety(rp, user)
        self._create_phases(rp)

        return rp

    def _apply_intent(self, rp: ResonanceProfile, intent: str) -> None:
        rp.beat_hz = _INTENT_BEAT.get(intent, 10.0)
        rp.carrier_hz = select_optimal_carrier(rp.beat_hz)
        band = _INTENT_BAND.get(intent, "alpha")
        rp.noise_type = NOISE_BY_BAND.get(band)
        rp.calculation_notes.append(f"intent={intent} → beat={rp.beat_hz}Hz, band={band}")

    def _apply_iaf(self, rp: ResonanceProfile, user: UserProfile) -> None:
        """IAF-relative targeting (Klimesch 1999): beat_hz = IAF × intent_factor."""
        if user.iaf_hz is None:
            return
        rp.iaf_hz = user.iaf_hz
        factor = _IAF_RELATIVE_FACTORS.get(rp.intent, 1.0)
        iaf_beat = max(0.5, user.iaf_hz * factor)
        rp.calculation_notes.append(
            f"IAF-relative (Klimesch 1999): IAF={user.iaf_hz}Hz × {factor} "
            f"= {iaf_beat:.1f}Hz (was {rp.beat_hz:.1f}Hz)"
        )
        rp.beat_hz = iaf_beat

    def _apply_dosha(self, rp: ResonanceProfile, user: UserProfile) -> None:
        if user.dosha is None:
            return
        mapping = _DOSHA_MAP.get(user.dosha)
        if mapping is None:
            return
        carrier, beat_mod, intensity, noise = mapping
        rp.carrier_hz = carrier
        rp.beat_hz *= beat_mod
        rp.intensity = intensity
        rp.noise_type = noise
        rp.calculation_notes.append(
            f"dosha={user.dosha} → carrier={carrier}Hz, intensity={intensity}"
        )

    def _apply_chronotype(
        self, rp: ResonanceProfile, user: UserProfile, current_hour: int | None
    ) -> None:
        if user.chronotype is None or current_hour is None:
            return
        mapping = _CHRONO_MAP.get(user.chronotype)
        if mapping is None:
            return
        start, end, c_mod, b_mod = mapping
        in_window = (
            start <= current_hour < end
            if start < end
            else (current_hour >= start or current_hour < end)
        )
        if in_window:
            rp.carrier_hz *= c_mod
            rp.beat_hz *= b_mod
            rp.calculation_notes.append(
                f"chronotype={user.chronotype}, hour={current_hour} (optimal window)"
            )
        else:
            rp.calculation_notes.append(
                f"chronotype={user.chronotype}, hour={current_hour} (outside optimal)"
            )

    def _apply_experience(self, rp: ResonanceProfile, user: UserProfile) -> None:
        sessions = user.experience_sessions
        if sessions < 10:
            level, mult = "beginner", 0.7
        elif sessions < 50:
            level, mult = "intermediate", 0.85
        elif sessions < 150:
            level, mult = "advanced", 1.0
        else:
            level, mult = "master", 1.1
        rp.intensity *= mult
        if user.sound_sensitivity > 0:
            rp.intensity *= 1.0 - user.sound_sensitivity * 0.3
        rp.intensity = max(0.1, min(rp.max_intensity, rp.intensity))
        rp.calculation_notes.append(
            f"experience={level} ({sessions} sessions), intensity={rp.intensity:.2f}"
        )

    def _apply_safety(self, rp: ResonanceProfile, user: UserProfile) -> None:
        if user.has_pacemaker:
            rp.has_contraindications = True
            rp.safety_notes.append("ABSOLUTE: cardiac pacemaker — session not recommended")
            rp.max_intensity = 0.0
        if user.has_epilepsy:
            rp.has_contraindications = True
            rp.safety_notes.append("Epilepsy: avoid photic stimulation, reduce intensity")
            rp.max_intensity = min(rp.max_intensity, 0.5)
            if rp.beat_hz >= 30.0:
                rp.beat_hz = 10.0
                rp.safety_notes.append("Gamma protocol replaced with alpha for safety")
        if user.has_heart_condition:
            rp.safety_notes.append("Heart condition: monitor heart rate during session")
        if user.is_pregnant:
            rp.safety_notes.append("Pregnancy: limited safety data, proceed with caution")
            rp.max_intensity = min(rp.max_intensity, 0.6)
        if user.has_psychiatric_condition:
            rp.safety_notes.append("Psychiatric condition: consult provider before use")
        rp.intensity = min(rp.intensity, rp.max_intensity)

    def _create_phases(self, rp: ResonanceProfile) -> None:
        total = rp.duration_min
        if total <= 10:
            rp.phases = [
                SessionPhase("main", total, rp.carrier_hz, rp.beat_hz, rp.intensity, 15.0, 15.0)
            ]
            return

        intro = min(5.0, total * 0.1)
        outro = min(5.0, total * 0.1)
        main = total - intro - outro

        rp.phases = [
            SessionPhase("intro", intro, rp.carrier_hz, rp.beat_hz, rp.intensity * 0.5, 30.0, 10.0),
            SessionPhase("main", main, rp.carrier_hz, rp.beat_hz, rp.intensity, 10.0, 10.0),
            SessionPhase("outro", outro, rp.carrier_hz, rp.beat_hz, rp.intensity * 0.3, 10.0, 30.0),
        ]
