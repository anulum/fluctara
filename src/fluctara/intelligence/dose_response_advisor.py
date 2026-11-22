# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Exposure Projection Advisor
"""Explain observed response patterns and uncalibrated prior projections."""

from __future__ import annotations

from dataclasses import dataclass
from enum import StrEnum
from typing import TypeAlias

from fluctara.intelligence.dose_response import (
    CarryoverDiagnostic,
    CarryoverStatus,
    DoseResponseModel,
    DoseResponseState,
)

EvidenceValue: TypeAlias = float | str | bool | None


class AdvisoryKind(StrEnum):
    """Truth-preserving categories exposed to API clients."""

    INSUFFICIENT_DATA = "insufficient_data"
    OBSERVED_RESPONSE_CHANGE = "observed_response_change"
    POPULATION_PRIOR_INTERVAL = "population_prior_interval"
    POPULATION_PRIOR_PROJECTION = "population_prior_projection"


class AdvisorySeverity(StrEnum):
    """How strongly the advisory should be surfaced."""

    INFO = "info"
    NOTICE = "notice"
    WARNING = "warning"


class AdvisoryBasis(StrEnum):
    """Evidence basis shown beside every message."""

    OBSERVED_UNCONTROLLED_PATTERN = "observed_uncontrolled_pattern"
    UNCALIBRATED_POPULATION_PRIOR = "uncalibrated_population_prior"


@dataclass(frozen=True)
class Advisory:
    """One deterministic message with evidence basis and claim boundary."""

    kind: AdvisoryKind
    severity: AdvisorySeverity
    basis: AdvisoryBasis
    message: str
    evidence: tuple[tuple[str, EvidenceValue], ...]
    claim_boundary: str


class DoseResponseAdvisor:
    """Explain observations and prior projections without personal-fit claims."""

    def __init__(
        self,
        *,
        mild_retention: float = 0.85,
        strong_retention: float = 0.70,
        ceiling_fraction: float = 0.9,
    ) -> None:
        """Set the advisory thresholds.

        A recent response retained below ``mild_retention`` of the early one is reported (a
        warning below ``strong_retention``); a projection at ``ceiling_fraction`` of the prior
        ceiling or more is reported as near it.
        """
        self.mild_retention = mild_retention
        self.strong_retention = strong_retention
        self.ceiling_fraction = ceiling_fraction

    def advise(self, model: DoseResponseModel) -> list[Advisory]:
        """Return observed-pattern and prior-model explanations for ``model``."""
        state = model.current_state()
        if state.session_count < 1:
            return [
                Advisory(
                    kind=AdvisoryKind.INSUFFICIENT_DATA,
                    severity=AdvisorySeverity.INFO,
                    basis=AdvisoryBasis.OBSERVED_UNCONTROLLED_PATTERN,
                    message=(
                        "No session observations are available. Model parameters remain "
                        "uncalibrated population priors."
                    ),
                    evidence=(("session_observation_count", state.session_count),),
                    claim_boundary="No personal parameter or response has been estimated",
                )
            ]

        advisories: list[Advisory] = []
        diagnostic = model.carryover_diagnostic(reduced_below=self.mild_retention)
        if diagnostic.status is CarryoverStatus.REDUCED_RECENT_RESPONSE:
            advisories.extend(self._response_change_advisories(diagnostic, state))
        advisories.append(
            self._projection_advisory(
                state,
                model.population_prior_next_session_interval_hours(),
            )
        )
        return advisories

    def _response_change_advisories(
        self,
        diagnostic: CarryoverDiagnostic,
        state: DoseResponseState,
    ) -> list[Advisory]:
        retention = float(diagnostic.retention_fraction or 0.0)
        drop_pct = (1.0 - retention) * 100.0
        severity = (
            AdvisorySeverity.WARNING
            if retention < self.strong_retention
            else AdvisorySeverity.NOTICE
        )
        observed = Advisory(
            kind=AdvisoryKind.OBSERVED_RESPONSE_CHANGE,
            severity=severity,
            basis=AdvisoryBasis.OBSERVED_UNCONTROLLED_PATTERN,
            message=(
                f"Recent observed response averaged {drop_pct:.0f}% below the early-session "
                "average. This may reflect carryover, context, adherence, noise or regression "
                "to the mean; it is not a fitted tolerance effect."
            ),
            evidence=(
                ("early_observed_response_mean", diagnostic.baseline_mean),
                ("recent_observed_response_mean", diagnostic.recent_mean),
                ("observed_retention_fraction", diagnostic.retention_fraction),
                ("confounders_controlled", diagnostic.confounders_controlled),
            ),
            claim_boundary=diagnostic.interpretation,
        )
        half_life = state.decay_half_life_prior
        interval = Advisory(
            kind=AdvisoryKind.POPULATION_PRIOR_INTERVAL,
            severity=AdvisorySeverity.INFO,
            basis=AdvisoryBasis.UNCALIBRATED_POPULATION_PRIOR,
            message=(
                f"The scheduling hypothesis uses a {half_life.value:.0f} h population-prior "
                "decay interval; it is not your half-life or a personalised recommendation."
                if half_life.value is not None
                else (
                    "The population-prior decay interval is undefined; no timing "
                    "hypothesis is available."
                )
            ),
            evidence=(
                ("population_prior_decay_half_life_h", half_life.value),
                ("prior_uncertainty", half_life.uncertainty.value),
            ),
            claim_boundary="Scheduling hypothesis only; no personal fit or recovery claim",
        )
        return [observed, interval]

    def _projection_advisory(
        self,
        state: DoseResponseState,
        next_interval_h: float | None,
    ) -> Advisory:
        ceiling = float(state.response_ceiling_prior.value or 0.0)
        current = float(state.projected_current_response_units)
        fraction = current / ceiling if ceiling > 0.0 else 0.0
        if fraction >= self.ceiling_fraction:
            message = (
                f"The prior-model projection is {fraction * 100:.0f}% of its configured "
                f"population-prior ceiling ({current:.0f}/{ceiling:.0f}). This is not a "
                "personal ceiling or evidence of benefit."
            )
        elif next_interval_h is None:
            message = (
                f"The prior-model projection is {current:.0f} of a configured {ceiling:.0f} "
                "ceiling. Its decay interval is undefined, so no timing hypothesis is available."
            )
        else:
            message = (
                f"The prior-model projection is {current:.0f} of a configured {ceiling:.0f} "
                f"ceiling. Its {next_interval_h:.0f} h interval is an uncalibrated scheduling "
                "hypothesis, not an optimised personal recommendation."
            )
        return Advisory(
            kind=AdvisoryKind.POPULATION_PRIOR_PROJECTION,
            severity=AdvisorySeverity.INFO,
            basis=AdvisoryBasis.UNCALIBRATED_POPULATION_PRIOR,
            message=message,
            evidence=(
                ("projected_current_response_units", round(current, 2)),
                ("population_prior_response_ceiling", round(ceiling, 2)),
                ("population_prior_next_interval_h", next_interval_h),
                ("personal_parameter_fit_available", False),
            ),
            claim_boundary="Projection only; no efficacy, optimum or personal parameter claim",
        )
