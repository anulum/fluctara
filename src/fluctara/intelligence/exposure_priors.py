# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Exposure Prior Contracts
"""Scientific-basis and uncertainty contracts for exposure projections."""

from __future__ import annotations

import math
from dataclasses import dataclass, field
from enum import StrEnum
from typing import cast


class PriorBasis(StrEnum):
    """Scientific basis of every unfitted model parameter."""

    UNCALIBRATED_POPULATION_PRIOR = "uncalibrated_population_prior"


class PriorUncertainty(StrEnum):
    """Whether a prior has owner-supplied bounds."""

    BOUNDED = "bounded"
    UNQUANTIFIED = "unquantified"
    UNDEFINED = "undefined"


class CarryoverStatus(StrEnum):
    """Non-causal comparison of early and recent observed response scores."""

    INSUFFICIENT_OBSERVATIONS = "insufficient_observations"
    STABLE_OBSERVED_PATTERN = "stable_observed_pattern"
    REDUCED_RECENT_RESPONSE = "reduced_recent_response"


@dataclass(frozen=True)
class PopulationPrior:
    """One unfitted parameter with no invented uncertainty interval."""

    value: float | None
    unit: str
    lower_bound: float | None = None
    upper_bound: float | None = None
    basis: PriorBasis = field(default=PriorBasis.UNCALIBRATED_POPULATION_PRIOR, init=False)
    uncertainty: PriorUncertainty = field(init=False)

    def __post_init__(self) -> None:
        """Check the value and bounds and set ``uncertainty``; ``ValueError`` when inconsistent."""
        if self.value is not None and not math.isfinite(self.value):
            raise ValueError("population-prior value must be finite")
        paired = (self.lower_bound is None) == (self.upper_bound is None)
        if not paired:
            raise ValueError("population-prior uncertainty requires both bounds")
        if self.value is None:
            if self.lower_bound is not None:
                raise ValueError("undefined population prior cannot carry bounds")
            status = PriorUncertainty.UNDEFINED
        elif self.lower_bound is None:
            status = PriorUncertainty.UNQUANTIFIED
        else:
            lower = self.lower_bound
            upper = cast(float, self.upper_bound)
            if not math.isfinite(lower) or not math.isfinite(upper):
                raise ValueError("population-prior bounds must be finite")
            if lower > self.value or self.value > upper:
                raise ValueError("population-prior value must lie within its bounds")
            status = PriorUncertainty.BOUNDED
        object.__setattr__(self, "uncertainty", status)


@dataclass(frozen=True)
class CarryoverDiagnostic:
    """Observed response comparison without a causal tolerance claim."""

    status: CarryoverStatus
    observation_count: int
    baseline_mean: float | None
    recent_mean: float | None
    retention_fraction: float | None
    confounders_controlled: bool = False
    interpretation: str = (
        "Observed pattern only; context, adherence, measurement noise and regression "
        "to the mean are uncontrolled"
    )


@dataclass
class SessionExposure:
    """One observed session converted to explicitly model-defined exposure units."""

    timestamp: float
    observed_response_score: float
    duration_min: float
    exposure_units: float


@dataclass
class DoseResponseState:
    """Observed exposure plus projections from unfitted population priors."""

    cumulative_exposure_units: float
    session_count: int
    last_session_time: float
    projected_peak_response_units: float
    projected_current_response_units: float
    response_ceiling_prior: PopulationPrior
    half_maximum_exposure_prior: PopulationPrior
    decay_rate_prior: PopulationPrior
    decay_half_life_prior: PopulationPrior
    personal_parameter_fit_available: bool = False
