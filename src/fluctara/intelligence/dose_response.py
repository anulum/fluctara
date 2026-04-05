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
        now = time.monotonic()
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
        now = time.monotonic()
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

    def reset(self) -> None:
        self._sessions.clear()
        self._cumulative_dose = 0.0
        self._last_time = 0.0
