# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Dose Response
"""Dose-response modelling for entrainment — pharmacokinetic analogy.

Rust path: current_state → py_dose_effect (191ns/call).

No product models cumulative entrainment exposure. Like drug PK:
each session adds 'dose', effect builds with repeated exposure,
plateaus at ceiling, decays between sessions.

Model: E(t) = E_max × (1 - e^{-D/ED50}) × e^{-λ(t - t_last)}

where D = cumulative dose, ED50 = half-maximal dose,
E_max = ceiling effect, λ = decay rate.
"""

from __future__ import annotations

import math
import time
from dataclasses import dataclass
from typing import Any

try:
    from fluctara_engine import py_dose_effect as _rust_dose

    _HAS_RUST = True
except ImportError:
    _HAS_RUST = False


@dataclass
class SessionDose:
    timestamp: float
    evs_score: float
    duration_min: float
    dose_units: float  # evs × duration


@dataclass
class DoseResponseState:
    cumulative_dose: float = 0.0
    session_count: int = 0
    last_session_time: float = 0.0
    peak_effect: float = 0.0
    current_effect: float = 0.0
    estimated_half_life_h: float = 48.0
    estimated_ceiling: float = 85.0


class DoseResponseModel:
    """Pharmacokinetic model for cumulative entrainment exposure."""

    def __init__(
        self,
        e_max: float = 85.0,
        ed50: float = 500.0,
        decay_rate: float = 0.015,
    ) -> None:
        self.e_max = e_max
        self.ed50 = ed50
        self.decay_rate = decay_rate  # per hour
        self._sessions: list[SessionDose] = []
        self._cumulative_dose = 0.0
        self._last_time = 0.0

    def add_session(self, evs_score: float, duration_min: float) -> DoseResponseState:
        # Wall clock (not monotonic): the decay tracks real hours since the last
        # session and must stay correct across a restart, so the timestamp has to
        # be a persistable absolute time rather than a process-relative one.
        now = time.time()
        dose = evs_score * duration_min / 100.0
        self._cumulative_dose += dose
        self._sessions.append(
            SessionDose(
                timestamp=now,
                evs_score=evs_score,
                duration_min=duration_min,
                dose_units=dose,
            )
        )
        self._last_time = now
        return self.current_state()

    def current_state(self) -> DoseResponseState:
        now = time.time()
        hours_since = (now - self._last_time) / 3600.0 if self._last_time > 0 else 0.0

        if _HAS_RUST:
            peak, current, half_life = _rust_dose(
                self._cumulative_dose,
                self.e_max,
                self.ed50,
                self.decay_rate,
                hours_since,
            )
        else:
            raw_effect = self.e_max * (1.0 - math.exp(-self._cumulative_dose / self.ed50))
            decayed = raw_effect * math.exp(-self.decay_rate * hours_since)
            half_life = math.log(2) / self.decay_rate if self.decay_rate > 0 else 999.0
            peak = round(raw_effect, 2)
            current = round(max(0.0, decayed), 2)
            half_life = round(half_life, 1)

        return DoseResponseState(
            cumulative_dose=round(self._cumulative_dose, 2),
            session_count=len(self._sessions),
            last_session_time=self._last_time,
            peak_effect=peak,
            current_effect=current,
            estimated_half_life_h=half_life,
            estimated_ceiling=self.e_max,
        )

    def optimal_next_session_hours(self) -> float:
        """Predict optimal time for next session — when effect decays to 50%."""
        if not self._sessions:
            return 0.0
        return math.log(2) / self.decay_rate if self.decay_rate > 0 else 24.0

    @property
    def session_responses(self) -> list[float]:
        """Per-session EVS response scores, oldest first.

        The cumulative-dose model tracks the effect *building* toward the ceiling; it
        does not by itself reveal a *declining* per-session response (tolerance). This
        raw series lets :class:`~fluctara.intelligence.dose_response_advisor` detect
        that habituation and ground a washout recommendation in it.
        """
        return [session.evs_score for session in self._sessions]

    def reset(self) -> None:
        self._sessions.clear()
        self._cumulative_dose = 0.0
        self._last_time = 0.0

    def to_dict(self) -> dict[str, Any]:
        """Serialise the model's config and accumulated exposure (JSON-safe)."""
        return {
            "e_max": self.e_max,
            "ed50": self.ed50,
            "decay_rate": self.decay_rate,
            "cumulative_dose": self._cumulative_dose,
            "last_time": self._last_time,
            "sessions": [
                [s.timestamp, s.evs_score, s.duration_min, s.dose_units] for s in self._sessions
            ],
        }

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> DoseResponseModel:
        """Rebuild a model from a serialised payload (a fresh one for ``None``)."""
        if not data:
            return cls()
        model = cls(
            e_max=float(data.get("e_max", 85.0)),
            ed50=float(data.get("ed50", 500.0)),
            decay_rate=float(data.get("decay_rate", 0.015)),
        )
        model._cumulative_dose = float(data.get("cumulative_dose", 0.0))
        model._last_time = float(data.get("last_time", 0.0))
        model._sessions = [
            SessionDose(
                timestamp=float(ts),
                evs_score=float(evs),
                duration_min=float(dur),
                dose_units=float(units),
            )
            for ts, evs, dur, units in data.get("sessions", [])
        ]
        return model
