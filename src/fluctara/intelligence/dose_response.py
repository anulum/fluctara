# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Exposure Projection
"""Uncalibrated population-prior exposure projection.

The exponential model is a scheduling hypothesis, not pharmacokinetics and not
a fitted personal dose-response curve. Observed session scores determine
exposure accumulation and carryover diagnostics; ceiling, half-maximum
exposure and decay remain explicitly labelled population priors.
"""

from __future__ import annotations

import math
import time
from collections.abc import Mapping
from dataclasses import asdict
from typing import TYPE_CHECKING, Any

from fluctara.intelligence.exposure_priors import (
    CarryoverDiagnostic,
    CarryoverStatus,
    DoseResponseState,
    PopulationPrior,
    PriorBasis,
    PriorUncertainty,
    SessionExposure,
)

if TYPE_CHECKING:
    from fluctara_engine import py_dose_effect as _rust_dose
else:
    try:
        from fluctara_engine import py_dose_effect as _rust_dose
    except ImportError:
        _rust_dose = None

_HAS_RUST = _rust_dose is not None

__all__ = [
    "CarryoverDiagnostic",
    "CarryoverStatus",
    "DoseResponseModel",
    "DoseResponseState",
    "PopulationPrior",
    "PriorBasis",
    "PriorUncertainty",
    "SessionExposure",
]


def _stored_bounds(value: Mapping[str, Any]) -> tuple[float, float] | None:
    lower = value.get("lower_bound")
    upper = value.get("upper_bound")
    if lower is None and upper is None:
        return None
    if lower is None or upper is None:
        raise ValueError("stored prior uncertainty requires both bounds")
    return float(lower), float(upper)


def _validate_bounds(
    label: str,
    bounds: tuple[float, float] | None,
    *,
    strictly_positive: bool,
) -> None:
    if bounds is None:
        return
    lower, upper = bounds
    lower_valid = lower > 0.0 if strictly_positive else lower >= 0.0
    if not lower_valid or upper < lower:
        qualifier = "positive" if strictly_positive else "non-negative"
        raise ValueError(f"{label} bounds must be ordered and {qualifier}")


class DoseResponseModel:
    """Project cumulative exposure using explicitly uncalibrated priors."""

    def __init__(
        self,
        e_max: float = 85.0,
        ed50: float = 500.0,
        decay_rate: float = 0.015,
        *,
        effect_ceiling_bounds: tuple[float, float] | None = None,
        half_maximum_exposure_bounds: tuple[float, float] | None = None,
        decay_rate_bounds: tuple[float, float] | None = None,
    ) -> None:
        """Set the three unfitted priors and their optional bounds; no sessions yet.

        Raises ``ValueError`` for a non-finite or negative prior, a non-positive ``ed50``, or
        bounds that are negative (for ``ed50`` not positive), unordered, not finite or do not
        contain their value.
        """
        if not math.isfinite(e_max) or e_max < 0.0:
            raise ValueError("effect-ceiling prior must be finite and non-negative")
        if not math.isfinite(ed50) or ed50 <= 0.0:
            raise ValueError("half-maximum exposure prior must be finite and positive")
        if not math.isfinite(decay_rate) or decay_rate < 0.0:
            raise ValueError("decay-rate prior must be finite and non-negative")
        _validate_bounds("response-ceiling prior", effect_ceiling_bounds, strictly_positive=False)
        _validate_bounds(
            "half-maximum exposure prior",
            half_maximum_exposure_bounds,
            strictly_positive=True,
        )
        _validate_bounds("decay-rate prior", decay_rate_bounds, strictly_positive=False)
        self.response_ceiling_prior = PopulationPrior(
            e_max,
            "projected response units",
            *(effect_ceiling_bounds or (None, None)),
        )
        self.half_maximum_exposure_prior = PopulationPrior(
            ed50,
            "exposure units",
            *(half_maximum_exposure_bounds or (None, None)),
        )
        self.decay_rate_prior = PopulationPrior(
            decay_rate,
            "per hour",
            *(decay_rate_bounds or (None, None)),
        )
        self._sessions: list[SessionExposure] = []
        self._cumulative_exposure = 0.0
        self._last_time = 0.0

    def _half_life_prior(self) -> PopulationPrior:
        rate = self.decay_rate_prior.value
        if rate is None or rate <= 0.0:
            return PopulationPrior(None, "hours")
        lower: float | None = None
        upper: float | None = None
        if (
            self.decay_rate_prior.lower_bound is not None
            and self.decay_rate_prior.upper_bound is not None
            and self.decay_rate_prior.lower_bound > 0.0
        ):
            lower = math.log(2) / self.decay_rate_prior.upper_bound
            upper = math.log(2) / self.decay_rate_prior.lower_bound
        return PopulationPrior(math.log(2) / rate, "hours", lower, upper)

    def add_session(self, evs_score: float, duration_min: float) -> DoseResponseState:
        """Append observed inputs; they do not fit the population-prior parameters."""
        if not math.isfinite(evs_score) or not math.isfinite(duration_min):
            raise ValueError("session exposure inputs must be finite")
        if not 0.0 <= evs_score <= 100.0 or duration_min <= 0.0:
            raise ValueError("session exposure inputs are outside their supported range")
        now = time.time()
        exposure = evs_score * duration_min / 100.0
        self._cumulative_exposure += exposure
        self._sessions.append(
            SessionExposure(
                timestamp=now,
                observed_response_score=evs_score,
                duration_min=duration_min,
                exposure_units=exposure,
            )
        )
        self._last_time = now
        return self.current_state()

    def current_state(self) -> DoseResponseState:
        """Return observations and clearly labelled prior-model projections."""
        now = time.time()
        hours_since = (now - self._last_time) / 3600.0 if self._last_time > 0 else 0.0
        ceiling = float(self.response_ceiling_prior.value or 0.0)
        midpoint = float(self.half_maximum_exposure_prior.value or 1.0)
        decay_rate = float(self.decay_rate_prior.value or 0.0)
        if _HAS_RUST:
            peak, current, _ = _rust_dose(
                self._cumulative_exposure,
                ceiling,
                midpoint,
                decay_rate,
                hours_since,
            )
        else:
            raw_response = ceiling * (1.0 - math.exp(-self._cumulative_exposure / midpoint))
            decayed = raw_response * math.exp(-decay_rate * hours_since)
            peak = round(raw_response, 2)
            current = round(max(0.0, decayed), 2)
        return DoseResponseState(
            cumulative_exposure_units=round(self._cumulative_exposure, 2),
            session_count=len(self._sessions),
            last_session_time=self._last_time,
            projected_peak_response_units=peak,
            projected_current_response_units=current,
            response_ceiling_prior=self.response_ceiling_prior,
            half_maximum_exposure_prior=self.half_maximum_exposure_prior,
            decay_rate_prior=self.decay_rate_prior,
            decay_half_life_prior=self._half_life_prior(),
        )

    def population_prior_next_session_interval_hours(self) -> float | None:
        """Return the prior decay half-life after exposure, never an optimum."""
        if not self._sessions:
            return None
        return self._half_life_prior().value

    def carryover_diagnostic(self, *, reduced_below: float = 0.85) -> CarryoverDiagnostic:
        """Compare early and recent observations without inferring causation."""
        if not 0.0 < reduced_below <= 1.0:
            raise ValueError("carryover diagnostic threshold must be in (0, 1]")
        responses = self.session_responses
        if len(responses) < 3:
            return CarryoverDiagnostic(
                CarryoverStatus.INSUFFICIENT_OBSERVATIONS,
                len(responses),
                None,
                None,
                None,
            )
        half = len(responses) // 2
        baseline = sum(responses[:half]) / half
        recent = sum(responses[half:]) / (len(responses) - half)
        if baseline <= 0.0:
            return CarryoverDiagnostic(
                CarryoverStatus.INSUFFICIENT_OBSERVATIONS,
                len(responses),
                round(baseline, 2),
                round(recent, 2),
                None,
            )
        retention = recent / baseline
        status = (
            CarryoverStatus.REDUCED_RECENT_RESPONSE
            if retention < reduced_below
            else CarryoverStatus.STABLE_OBSERVED_PATTERN
        )
        return CarryoverDiagnostic(
            status,
            len(responses),
            round(baseline, 2),
            round(recent, 2),
            round(retention, 3),
        )

    @property
    def session_responses(self) -> list[float]:
        """Observed per-session response scores, oldest first."""
        return [session.observed_response_score for session in self._sessions]

    def reset(self) -> None:
        """Clear observed exposure without changing declared priors."""
        self._sessions.clear()
        self._cumulative_exposure = 0.0
        self._last_time = 0.0

    def to_dict(self) -> dict[str, Any]:
        """Serialize priors, uncertainty and observed exposure as JSON-safe values."""
        return {
            "response_ceiling_prior": asdict(self.response_ceiling_prior),
            "half_maximum_exposure_prior": asdict(self.half_maximum_exposure_prior),
            "decay_rate_prior": asdict(self.decay_rate_prior),
            "cumulative_exposure_units": self._cumulative_exposure,
            "last_time": self._last_time,
            "sessions": [
                [
                    item.timestamp,
                    item.observed_response_score,
                    item.duration_min,
                    item.exposure_units,
                ]
                for item in self._sessions
            ],
        }

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> DoseResponseModel:
        """Read current and legacy records without promoting legacy defaults to fits."""
        if not data:
            return cls()
        ceiling = data.get("response_ceiling_prior", data.get("effect_ceiling_prior", {}))
        midpoint = data.get("half_maximum_exposure_prior", {})
        decay = data.get("decay_rate_prior", {})
        model = cls(
            e_max=float(ceiling.get("value", data.get("e_max", 85.0))),
            ed50=float(midpoint.get("value", data.get("ed50", 500.0))),
            decay_rate=float(decay.get("value", data.get("decay_rate", 0.015))),
            effect_ceiling_bounds=_stored_bounds(ceiling),
            half_maximum_exposure_bounds=_stored_bounds(midpoint),
            decay_rate_bounds=_stored_bounds(decay),
        )
        model._cumulative_exposure = float(
            data.get("cumulative_exposure_units", data.get("cumulative_dose", 0.0))
        )
        model._last_time = float(data.get("last_time", 0.0))
        model._sessions = [
            SessionExposure(
                timestamp=float(timestamp),
                observed_response_score=float(response),
                duration_min=float(duration),
                exposure_units=float(exposure),
            )
            for timestamp, response, duration, exposure in data.get("sessions", [])
        ]
        return model
