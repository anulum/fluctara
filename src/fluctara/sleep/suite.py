# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Sleep Suite
"""Direct in-memory facade for the same reported-record contract as the REST store.

Returned dataclasses are independent snapshots. Records contain caller reports,
editorial tone choices and explicit unknown measurements, without output emission.
"""

from __future__ import annotations

import math
from dataclasses import dataclass, field
from enum import StrEnum
from typing import Any, TypedDict

from fluctara.sleep.observations import (
    STAGE_FREQUENCIES as STAGE_FREQUENCIES,
)
from fluctara.sleep.observations import (
    DreamProtocol as DreamProtocol,
)
from fluctara.sleep.observations import (
    SleepStage as SleepStage,
)
from fluctara.sleep.orm_store import ORMSleepStore


class CircadianPhase(StrEnum):
    """Retained civil-clock labels, not physiological phase measurements."""

    MORNING = "morning"
    AFTERNOON = "afternoon"
    EVENING = "evening"
    NIGHT = "night"
    LATE_NIGHT = "late_night"


@dataclass
class SleepSession:
    """Reported session snapshot with stage labels/minutes and unknown quality.

    Times identify recording/completion. ``target_stage`` and ``current_stage``
    are caller labels; ``total_deep_min`` and ``total_rem_min`` sum reported
    entries. ``sleep_score`` is unavailable. Each history entry carries source;
    ``measurement_source`` labels the document's provenance.
    """

    session_id: str
    started_at: str
    target_stage: str = "n3"
    current_stage: str = "awake"
    stages_history: list[dict[str, Any]] = field(default_factory=list)
    total_deep_min: float = 0.0
    total_rem_min: float = 0.0
    sleep_score: float | None = None
    ended_at: str | None = None
    measurement_source: str = "user_report"


@dataclass
class CircadianProfile:
    """Declared chronotype/HH:MM inputs with no measured hormone/light data.

    ``optimal_nap_window``, ``melatonin_onset_est`` and ``light_exposure_min``
    remain unknown. ``user_id`` is the direct-library owner key; the API obtains
    its key from the authenticated account. No timezone or sleep detection.
    """

    user_id: str
    chronotype: str = "intermediate"
    wake_time: str = "07:00"
    sleep_time: str = "23:00"
    optimal_nap_window: str | None = None
    melatonin_onset_est: str | None = None
    light_exposure_min: float | None = None
    measurement_source: str = "user_report"


@dataclass
class DreamSession:
    """Journal-intent snapshot with unvalidated tone Hz and no emitted cues.

    ``rem_detected`` is unknown, ``cue_requests`` counts declared intents and
    ``lucidity_cues_sent`` is zero because no output transport exists here.
    Narrative and timestamps describe caller recording, never dream detection.
    """

    session_id: str
    protocol: str
    started_at: str
    target_frequency: float = 6.3
    rem_detected: bool | None = None
    lucidity_cues_sent: int = 0
    dream_report: str = ""
    ended_at: str | None = None
    cue_requests: int = 0
    output_emitted: bool = False
    frequency_source: str = "editorial_catalogue"
    measurement_source: str = "user_report"


class SleepSuite:
    """Compatibility facade over the canonical store's explicit no-DB implementation.

    All reported-record semantics are shared with ORMSleepStore, removing the
    previous contradictory scoring and clock implementations. No SQL connection
    or global state is created. Obtain fresh independent snapshots after writes.
    """

    def __init__(self) -> None:
        """Create isolated record memory for this direct-library instance."""
        self._records = ORMSleepStore()

    def start_sleep_session(self, target_stage: str = "n3") -> SleepSession:
        """Open a reported-stage document with a validated label."""
        return SleepSession(**self._records.start_sleep_session(target_stage))

    def update_stage(
        self, session_id: str, stage: str, duration_min: float = 0.0
    ) -> dict[str, Any] | None:
        """Append bounded reported minutes to an open document; no physiological output."""
        return self._records.update_stage(session_id, stage, duration_min)

    def stop_sleep_session(self, session_id: str) -> SleepSession | None:
        """Complete once with unknown score, or return None for an absent document."""
        record = self._records.stop_sleep_session(session_id)
        return SleepSession(**record) if record is not None else None

    def get_sleep_session(self, session_id: str) -> dict[str, Any] | None:
        """Return an independent reported snapshot, or None when absent."""
        return self._records.get_sleep_session(session_id)

    def list_sleep_sessions(self, limit: int = 20) -> list[dict[str, Any]]:
        """List at most 100 independent reported snapshots in reverse insertion order."""
        return self._records.list_sleep_sessions(limit)

    def set_circadian_profile(
        self,
        user_id: str,
        chronotype: str = "intermediate",
        wake_time: str = "07:00",
        sleep_time: str = "23:00",
    ) -> CircadianProfile:
        """Save the caller's validated clock preferences and self-description."""
        return CircadianProfile(
            **self._records.set_circadian_profile(user_id, chronotype, wake_time, sleep_time)
        )

    def get_circadian_profile(self, user_id: str) -> dict[str, Any] | None:
        """Read declared preferences without guessing measurements or persisting defaults."""
        return self._records.get_circadian_profile(user_id)

    def get_circadian_recommendation(self, user_id: str, current_hour: int) -> dict[str, Any]:
        """Evaluate labelled editorial rules on the caller's civil clock."""
        return self._records.get_circadian_recommendation(user_id, current_hour)

    def start_dream_session(self, protocol: str = "lucid_induction") -> DreamSession:
        """Start a validated journal intent and declared, unqualified tone choice."""
        return DreamSession(**self._records.start_dream_session(protocol))

    def send_lucidity_cue(self, session_id: str) -> dict[str, Any] | None:
        """Record an intent while explicitly reporting no emitted signal."""
        return self._records.send_lucidity_cue(session_id)

    def stop_dream_session(self, session_id: str, dream_report: str = "") -> DreamSession | None:
        """Freeze a bounded narrative once; an identical repeated stop is stable."""
        record = self._records.stop_dream_session(session_id, dream_report)
        return DreamSession(**record) if record is not None else None

    def list_dream_sessions(self, limit: int = 20) -> list[dict[str, Any]]:
        """List at most 100 independent journal-intent snapshots, newest first."""
        return self._records.list_dream_sessions(limit)


class SessionAdjustment(TypedDict):
    """Unqualified editorial session-intensity suggestion derived from running sleep deficit."""

    intensity_factor: float
    recommended_protocol: str | None
    note: str


def _finite_float(value: float, name: str) -> float:
    """Reject booleans, non-numeric values, and non-finite floats before bounds checks."""
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise ValueError(f"{name} must be a finite number")
    numeric = float(value)
    if not math.isfinite(numeric):
        raise ValueError(f"{name} must be a finite number")
    return numeric


class SleepDebtTracker:
    """Track an editorial running difference from a caller-chosen sleep target.

    Maintains running deficit relative to target hours per night.
    This arithmetic is not the Borbély two-process model or a measured sleep
    deficit. Returned adjustment factors are unqualified editorial choices;
    this class neither drives output nor establishes a treatment effect.
    """

    def __init__(self, target_hours: float = 8.0, decay_rate: float = 0.1) -> None:
        """Choose an editorial target in hours; no sensor data is obtained.

        Parameters
        ----------
        target_hours : float
            Positive finite daily sleep target in hours, bounded within ``(0, 24]``.
            Defaults to ``8.0``.
        decay_rate : float
            Finite editorial decay parameter within ``[0, 1]``.
            Defaults to ``0.1``.

        Raises
        ------
        ValueError
            If ``target_hours`` or ``decay_rate`` is a boolean, non-numeric,
            non-finite, or outside its declared bounds.
        """
        checked_target = _finite_float(target_hours, "target_hours")
        if not 0.0 < checked_target <= 24.0:
            raise ValueError("target_hours must be within (0, 24]")
        checked_decay = _finite_float(decay_rate, "decay_rate")
        if not 0.0 <= checked_decay <= 1.0:
            raise ValueError("decay_rate must be within [0, 1]")
        self.target_hours = checked_target
        self.decay_rate = checked_decay
        self._debt_hours: float = 0.0
        self._log: list[dict[str, float]] = []

    def log_sleep(self, hours: float) -> float:
        """Record caller-reported hours and return the editorial running difference.

        Shortfall nights add ``target_hours - hours`` to the running deficit;
        oversleep nights recover ``0.7`` times the surplus above ``target_hours``
        down to a floor of ``0.0`` hours.

        Parameters
        ----------
        hours : float
            Finite caller-reported sleep duration within ``[0, 24]`` hours.

        Returns
        -------
        float
            Updated editorial running deficit in hours, rounded to two decimal places.

        Raises
        ------
        ValueError
            If ``hours`` is a boolean, non-numeric, non-finite, or outside ``[0, 24]``.
        """
        checked_hours = _finite_float(hours, "hours")
        if not 0.0 <= checked_hours <= 24.0:
            raise ValueError("hours must be within [0, 24]")
        deficit = self.target_hours - checked_hours
        if deficit >= 0.0:
            self._debt_hours += deficit
        else:
            # Partial recovery: sleeping extra reduces debt with diminishing returns.
            self._debt_hours = max(0.0, self._debt_hours + deficit * 0.7)
        rounded = round(self._debt_hours, 2)
        self._log.append({"hours": checked_hours, "debt_after": rounded})
        return rounded

    @property
    def current_debt_hours(self) -> float:
        """Return the editorial running difference in hours, rounded to two places."""
        return round(self._debt_hours, 2)

    def recommended_session_adjustment(self) -> SessionAdjustment:
        """Return unqualified editorial factors; this method does not control output."""
        if self._debt_hours > 10:
            return {
                "intensity_factor": 0.6,
                "recommended_protocol": "sleep",
                "note": "Severe sleep debt — prioritise sleep over entrainment",
            }
        if self._debt_hours > 5:
            return {
                "intensity_factor": 0.8,
                "recommended_protocol": "relaxation",
                "note": "Moderate sleep debt — use calming protocols",
            }
        return {
            "intensity_factor": 1.0,
            "recommended_protocol": None,
            "note": "Sleep debt within normal range",
        }

    def reset(self) -> None:
        """Clear the reported-hour log and editorial running difference."""
        self._debt_hours = 0.0
        self._log.clear()
