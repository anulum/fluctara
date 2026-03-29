# Fluctara Engine
# Copyright concepts (c) 1996-2026 Miroslav Sotek. All rights reserved.
# Copyright code (c) 2023-2026 Miroslav Sotek. All rights reserved.
# ORCID: https://orcid.org/0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# License: GNU AGPL v3 | Commercial licensing available
"""Washout period tracker — measures post-session entrainment decay.

How long does the entrainment effect persist after a session ends?
Track EVS/baseline decay over hours. Estimate personal half-life.

Model: E(t) = E_peak × e^{-λt}
Half-life: t½ = ln(2) / λ
"""

from __future__ import annotations

import math
from dataclasses import dataclass, field


@dataclass
class DecayObservation:
    hours_since_session: float
    measured_effect: float  # EVS or coherence


class WashoutTracker:
    """Track post-session effect decay and estimate personal half-life."""

    def __init__(self) -> None:
        self._observations: list[DecayObservation] = []
        self._peak_effect: float = 0.0

    def set_peak(self, peak_evs: float) -> None:
        self._peak_effect = peak_evs

    def record_baseline(self, measured_effect: float, hours_since_session: float) -> None:
        self._observations.append(
            DecayObservation(hours_since_session, measured_effect)
        )

    def estimate_half_life(self) -> float | None:
        """Estimate decay half-life via log-linear regression.

        Returns hours, or None if insufficient data.
        """
        if self._peak_effect <= 0 or len(self._observations) < 2:
            return None

        # Filter valid observations
        valid = [
            (o.hours_since_session, o.measured_effect)
            for o in self._observations
            if o.measured_effect > 0 and o.hours_since_session > 0
        ]
        if len(valid) < 2:
            return None

        # Log-linear fit: ln(E) = ln(E_peak) - λt
        log_ratios = []
        times = []
        for t, e in valid:
            ratio = e / self._peak_effect
            if 0 < ratio < 1:
                log_ratios.append(math.log(ratio))
                times.append(t)

        if len(times) < 2:
            return None

        # Linear regression: log_ratio = -λ × time
        n = len(times)
        sx = sum(times)
        sy = sum(log_ratios)
        sxy = sum(t * lr for t, lr in zip(times, log_ratios))
        sxx = sum(t * t for t in times)
        denom = n * sxx - sx * sx
        if abs(denom) < 1e-30:
            return None

        slope = (n * sxy - sx * sy) / denom  # should be negative
        if slope >= 0:
            return None  # effect not decaying

        decay_rate = -slope
        return math.log(2) / decay_rate

    def effect_remaining(self, hours_since: float) -> float:
        """Predict remaining effect at `hours_since` after session."""
        half_life = self.estimate_half_life()
        if half_life is None or half_life <= 0:
            return 0.0
        decay_rate = math.log(2) / half_life
        return self._peak_effect * math.exp(-decay_rate * hours_since)

    def reset(self) -> None:
        self._observations.clear()
        self._peak_effect = 0.0
