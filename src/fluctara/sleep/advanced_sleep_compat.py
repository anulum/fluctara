# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Advanced Sleep Compatibility
"""Standalone-compatible advanced sleep service.

The service classifies chronotypes, recommends listening protocols by chronotype and
time of day, and calculates sleep debt with a recovery plan. Sleep audio is rendered by
:mod:`fluctara.sleep.sleep_audio` at :attr:`AdvancedSleepCompatService.sample_rate`.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import UTC, datetime
from enum import StrEnum
from typing import Any

from fluctara.first_use import made_once
from fluctara.platform.account_time import account_local_time
from fluctara.refusals import RequestRefusal
from fluctara.sleep.sleep_audio import HIGHEST_PARTIAL_HZ, SAMPLE_RATE


class Chronotype(StrEnum):
    """Chronotype of the Breus classification."""

    LION = "lion"
    BEAR = "bear"
    WOLF = "wolf"
    DOLPHIN = "dolphin"


class PolyphasicSchedule(StrEnum):
    """Polyphasic sleep schedule the service lists."""

    MONOPHASIC = "monophasic"
    BIPHASIC = "biphasic"
    EVERYMAN = "everyman"
    UBERMAN = "uberman"
    DYMAXION = "dymaxion"
    DUAL_CORE = "dual_core"


@dataclass(frozen=True)
class CircadianProfile:
    """Ideal daily timings of a chronotype."""

    chronotype: Chronotype
    ideal_wake_time: str
    ideal_sleep_time: str
    melatonin_onset: str
    cortisol_peak: str
    temperature_nadir: str
    alertness_peaks: list[str] = field(default_factory=list)
    alertness_dips: list[str] = field(default_factory=list)


def _now() -> datetime:
    """Return the current UTC time."""
    return datetime.now(UTC)


def _night_value(value: Any, maximum: float) -> float:
    """Parse a nonnegative quantity, rejecting flags, non-finite values and excesses."""
    if isinstance(value, bool):
        raise ValueError("Expected a numeric quantity")
    number = float(value)
    if not 0 <= number <= maximum:
        raise ValueError("Night value outside the supported range")
    return number


class SleepDebtCalculator:
    """Accumulate nights of sleep and derive debt and a recovery plan."""

    def __init__(self, ideal_sleep_hours: float = 8.0) -> None:
        """Start an empty history against ``ideal_sleep_hours`` per night."""
        self.ideal_sleep_hours = ideal_sleep_hours
        self.sleep_history: list[dict[str, Any]] = []

    def log_sleep(self, date: str, hours_slept: float, quality_score: float = 1.0) -> None:
        """Record one night; effective hours are the hours slept times the quality."""
        self.sleep_history.append(
            {
                "date": date,
                "hours": hours_slept,
                "quality": quality_score,
                "effective_hours": hours_slept * quality_score,
            }
        )

    def calculate_sleep_debt(self, days: int = 7) -> dict[str, Any]:
        """Return ideal, actual and missing hours over the last ``days`` nights."""
        if len(self.sleep_history) >= days:
            recent_sleep = self.sleep_history[-days:]
        else:
            recent_sleep = self.sleep_history
        total_ideal = self.ideal_sleep_hours * len(recent_sleep)
        total_actual = sum(entry["effective_hours"] for entry in recent_sleep)
        debt = max(0.0, total_ideal - total_actual)
        average = total_actual / len(recent_sleep) if recent_sleep else 0.0
        severity = "minimal" if debt < 5 else "moderate" if debt < 10 else "severe"
        return {
            "period_days": len(recent_sleep),
            "ideal_hours": round(total_ideal, 2),
            "actual_hours": round(total_actual, 2),
            "debt_hours": round(debt, 2),
            "average_per_night": round(average, 2),
            "debt_severity": severity,
        }

    def generate_recovery_plan(self, debt_hours: float) -> list[dict[str, Any]]:
        """Plan up to 14 nights, each recovering 30 % of the remaining debt, at most 2 h."""
        nights: list[dict[str, Any]] = []
        remaining = float(debt_hours)
        day = 1
        while remaining > 1.0 and day <= 14:
            extra_sleep = min(remaining * 0.3, 2.0)
            total_sleep = self.ideal_sleep_hours + extra_sleep
            remaining = max(0.0, remaining - extra_sleep)
            nights.append(
                {
                    "day": day,
                    "recommended_sleep": round(total_sleep, 1),
                    "extra_hours": round(extra_sleep, 1),
                    "remaining_debt_after": round(remaining, 1),
                }
            )
            day += 1
        return nights


class AdvancedSleepCompatService:
    """Chronotype, protocol and sleep-debt answers, and the sample rate of sleep audio."""

    def __init__(self, sample_rate: int = SAMPLE_RATE) -> None:
        """Keep the chronotype profiles and the rate sleep audio is rendered at."""
        if sample_rate <= 2.0 * HIGHEST_PARTIAL_HZ:
            raise ValueError(f"sample_rate must exceed {2.0 * HIGHEST_PARTIAL_HZ:g} Hz")
        self._sample_rate = sample_rate
        self._chronotype_profiles = {
            Chronotype.LION: CircadianProfile(
                chronotype=Chronotype.LION,
                ideal_wake_time="05:30",
                ideal_sleep_time="21:30",
                melatonin_onset="20:00",
                cortisol_peak="06:30",
                temperature_nadir="03:30",
                alertness_peaks=["08:00", "12:00"],
                alertness_dips=["14:00", "19:00"],
            ),
            Chronotype.BEAR: CircadianProfile(
                chronotype=Chronotype.BEAR,
                ideal_wake_time="07:00",
                ideal_sleep_time="23:00",
                melatonin_onset="21:30",
                cortisol_peak="08:00",
                temperature_nadir="04:30",
                alertness_peaks=["10:00", "14:00"],
                alertness_dips=["15:00", "20:00"],
            ),
            Chronotype.WOLF: CircadianProfile(
                chronotype=Chronotype.WOLF,
                ideal_wake_time="09:00",
                ideal_sleep_time="01:00",
                melatonin_onset="23:30",
                cortisol_peak="10:00",
                temperature_nadir="06:00",
                alertness_peaks=["12:00", "18:00"],
                alertness_dips=["08:00", "14:00"],
            ),
            Chronotype.DOLPHIN: CircadianProfile(
                chronotype=Chronotype.DOLPHIN,
                ideal_wake_time="06:30",
                ideal_sleep_time="23:30",
                melatonin_onset="22:00",
                cortisol_peak="07:30",
                temperature_nadir="04:00",
                alertness_peaks=["10:00", "16:00"],
                alertness_dips=["13:00", "21:00"],
            ),
        }

    @property
    def sample_rate(self) -> int:
        """Return the sample rate of sleep audio in hertz."""
        return self._sample_rate

    def get_status(self) -> dict[str, Any]:
        """Return the phase, components, session types, chronotypes and schedules."""
        return {
            "phase": 39,
            "name": "Advanced Sleep Technology",
            "version": "1.0.0",
            "components": {
                "closed_loop_sleep": True,
                "circadian_optimizer": True,
                "dream_enhancement": True,
                "sleep_debt_calculator": True,
                "polyphasic_support": True,
            },
            "session_types": [
                "sleep_induction",
                "rem_enhancement",
                "wbtb",
                "power_nap",
                "core_sleep",
                "reality_check",
            ],
            "chronotypes": [item.value for item in Chronotype],
            "polyphasic_schedules": [item.value for item in PolyphasicSchedule],
        }

    def assess_chronotype(self, meq_score: int) -> dict[str, Any]:
        """Return the chronotype of a morningness-eveningness score and its profile."""
        chronotype = self._determine_chronotype(meq_score)
        profile = self._chronotype_profiles[chronotype]
        return {
            "chronotype": chronotype.value,
            "profile": {
                "ideal_wake_time": profile.ideal_wake_time,
                "ideal_sleep_time": profile.ideal_sleep_time,
                "melatonin_onset": profile.melatonin_onset,
                "cortisol_peak": profile.cortisol_peak,
                "alertness_peaks": profile.alertness_peaks,
                "alertness_dips": profile.alertness_dips,
            },
        }

    def get_chronotype_protocol(
        self, chronotype: str, goal: str = "sleep", *, user_id: str | None = None
    ) -> dict[str, Any]:
        """Return the protocol for ``goal``; for sleep use the hours until local bedtime."""
        try:
            chrono = Chronotype(chronotype)
        except ValueError:
            # Name the allowed values instead of the enum's own message.
            allowed = ", ".join(member.value for member in Chronotype)
            raise RequestRefusal(f"chronotype must be one of: {allowed}") from None
        profile = self._chronotype_profiles[chrono]

        if goal == "sleep":
            hour = account_local_time(user_id, _now()).hour
            ideal_hour = int(profile.ideal_sleep_time.split(":")[0])
            hours_until_sleep = (ideal_hour - hour) % 24
            if hours_until_sleep <= 2:
                return {
                    "protocol": "deep_relaxation",
                    "binaural_freq": 4.0,
                    "base_freq": 150,
                    "noise_color": "brown",
                    "volume": 0.3,
                    "duration_minutes": 30,
                    "description": "Pre-sleep deep relaxation",
                }
            if hours_until_sleep <= 4:
                return {
                    "protocol": "wind_down",
                    "binaural_freq": 8.0,
                    "base_freq": 180,
                    "noise_color": "pink",
                    "volume": 0.35,
                    "duration_minutes": 20,
                    "description": "Evening wind-down alpha state",
                }
            return {
                "protocol": "light_relaxation",
                "binaural_freq": 10.0,
                "base_freq": 200,
                "noise_color": "pink",
                "volume": 0.4,
                "duration_minutes": 15,
                "description": "Daytime relaxation",
            }

        if goal == "wake":
            return {
                "protocol": "energize",
                "binaural_freq": 14.0,
                "base_freq": 250,
                "noise_color": "white",
                "volume": 0.5,
                "duration_minutes": 10,
                "description": "Morning energizing protocol",
            }

        if goal == "focus":
            return {
                "protocol": "focus_enhancement",
                "binaural_freq": 40.0,
                "base_freq": 300,
                "noise_color": "pink",
                "volume": 0.4,
                "duration_minutes": 25,
                "description": "Gamma focus enhancement",
            }

        return {"protocol": "default", "description": "Default relaxation"}

    def calculate_sleep_debt(self, sleep_history: list[dict[str, Any]]) -> dict[str, Any]:
        """Estimate debt for this request alone, weighting nightly hours by quality.

        Hours range from 0 to 24 and quality from 0 to 1 inclusive. The tracker
        and all supplied dates are local to this call.
        """
        tracker = SleepDebtCalculator()
        for entry in sleep_history:
            tracker.log_sleep(
                date=str(entry.get("date", _now().date().isoformat())),
                hours_slept=_night_value(entry.get("hours", 7), 24),
                quality_score=_night_value(entry.get("quality", 1.0), 1),
            )
        debt = tracker.calculate_sleep_debt()
        return {
            "debt": debt,
            "recovery_plan": tracker.generate_recovery_plan(float(debt["debt_hours"])),
        }

    def _determine_chronotype(self, meq_score: int) -> Chronotype:
        """Map a score to lion (≥ 70), bear (≥ 50), wolf (≥ 30) or dolphin."""
        if meq_score >= 70:
            return Chronotype.LION
        if meq_score >= 50:
            return Chronotype.BEAR
        if meq_score >= 30:
            return Chronotype.WOLF
        return Chronotype.DOLPHIN


_service: AdvancedSleepCompatService | None = None


@made_once
def get_advanced_sleep_compat_service() -> AdvancedSleepCompatService:
    """Return the process-wide advanced sleep service, creating it on first use."""
    global _service
    if _service is None:
        _service = AdvancedSleepCompatService()
    return _service
