# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Washout
"""Washout period tracker — measures post-session entrainment decay.

How long does the entrainment effect persist after a session ends?
Track EVS/baseline decay over hours. Estimate personal half-life.

Model: E(t) = E_peak × e^{-λt}
Half-life: t½ = ln(2) / λ

Rust path: estimate_half_life → py_estimate_half_life (log-linear OLS regression).
"""

from __future__ import annotations

import math
from dataclasses import dataclass
from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    from fluctara_engine import py_estimate_half_life as _rust_half_life
else:
    try:
        from fluctara_engine import py_estimate_half_life as _rust_half_life
    except ImportError:
        _rust_half_life = None

_HAS_RUST = _rust_half_life is not None


@dataclass
class DecayObservation:
    """An effect measured some hours after a session."""

    hours_since_session: float
    measured_effect: float  # EVS or coherence


class WashoutTracker:
    """Track post-session effect decay and estimate personal half-life."""

    def __init__(self) -> None:
        """Start with no peak and no observations."""
        self._observations: list[DecayObservation] = []
        self._peak_effect: float = 0.0

    def set_peak(self, peak_evs: float) -> None:
        """Set the session's peak effect that the decay is measured against."""
        self._peak_effect = peak_evs

    def record_baseline(self, measured_effect: float, hours_since_session: float) -> None:
        """Record an effect measured ``hours_since_session`` after the session."""
        self._observations.append(DecayObservation(hours_since_session, measured_effect))

    def estimate_half_life(self) -> float | None:
        """Estimate decay half-life via log-linear regression.

        Returns hours, or None if insufficient data.
        Rust path: py_estimate_half_life (OLS on ln(E/E_peak) vs time).
        """
        if self._peak_effect <= 0 or len(self._observations) < 2:
            return None

        times = [o.hours_since_session for o in self._observations]
        effects = [o.measured_effect for o in self._observations]

        if _HAS_RUST:
            result: float | None = _rust_half_life(self._peak_effect, times, effects)
            return result

        valid = [(t, e) for t, e in zip(times, effects, strict=True) if e > 0 and t > 0]
        if len(valid) < 2:
            return None

        log_ratios = []
        valid_times = []
        for t, e in valid:
            ratio = e / self._peak_effect
            if 0 < ratio < 1:
                log_ratios.append(math.log(ratio))
                valid_times.append(t)

        if len(valid_times) < 2:
            return None

        n = len(valid_times)
        sx = sum(valid_times)
        sy = sum(log_ratios)
        sxy = sum(t * lr for t, lr in zip(valid_times, log_ratios, strict=True))
        sxx = sum(t * t for t in valid_times)
        denom = n * sxx - sx * sx
        if abs(denom) < 1e-30:
            return None

        slope = (n * sxy - sx * sy) / denom
        if slope >= 0:
            return None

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
        """Forget the peak and every observation."""
        self._observations.clear()
        self._peak_effect = 0.0

    def to_dict(self) -> dict[str, Any]:
        """Serialise the tracker's peak and decay observations (JSON-safe)."""
        return {
            "peak_effect": self._peak_effect,
            "observations": [
                [o.hours_since_session, o.measured_effect] for o in self._observations
            ],
        }

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> WashoutTracker:
        """Rebuild a tracker from a serialised payload (empty for ``None``)."""
        tracker = cls()
        if data:
            tracker._peak_effect = float(data.get("peak_effect", 0.0))
            tracker._observations = [
                DecayObservation(float(hours), float(effect))
                for hours, effect in data.get("observations", [])
            ]
        return tracker
