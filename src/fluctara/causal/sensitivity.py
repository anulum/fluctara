# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Bounded causal missingness sensitivity
"""Worst-case outcome-bound sensitivity without imputation or response models."""

from __future__ import annotations

from fluctara.causal.analysis_data import AnalysisRow, prepare_analysis_rows
from fluctara.causal.contracts import (
    AssignedAction,
    AssignmentReceipt,
    CausalProtocol,
    ProximalObservation,
)
from fluctara.causal.native import wcls_constant_effect
from fluctara.causal.results import MissingnessSensitivity


def _effect(
    protocol: CausalProtocol,
    rows: tuple[AnalysisRow, ...],
    *,
    intervention_fill: float,
    baseline_fill: float,
) -> float:
    actions: list[bool] = []
    probabilities: list[float] = []
    outcomes: list[float] = []
    for row in rows:
        intervention = row.receipt.action is AssignedAction.INTERVENTION
        outcome = row.observation.outcome_value
        if outcome is None:
            outcome = intervention_fill if intervention else baseline_fill
        actions.append(intervention)
        probabilities.append(row.receipt.intervention_probability)
        outcomes.append(outcome)
    return wcls_constant_effect(
        tuple(actions),
        tuple(probabilities),
        tuple(outcomes),
        centring_probability=protocol.centring_probability,
        hac_lag=protocol.hac_lag,
    ).effect


def assess_missingness(
    protocol: CausalProtocol,
    receipts: tuple[AssignmentReceipt, ...],
    observations: tuple[ProximalObservation, ...],
    analysis_look: int,
) -> MissingnessSensitivity:
    """Bound the WCLS effect under intervention-adverse missing outcomes."""

    rows, gates = prepare_analysis_rows(protocol, receipts, observations, analysis_look)
    if gates or len(rows) < 3:
        raise ValueError("complete aligned analysis rows are required for sensitivity")
    lower = _effect(
        protocol,
        rows,
        intervention_fill=protocol.outcome_lower,
        baseline_fill=protocol.outcome_upper,
    )
    upper = _effect(
        protocol,
        rows,
        intervention_fill=protocol.outcome_upper,
        baseline_fill=protocol.outcome_lower,
    )
    lower, upper = min(lower, upper), max(lower, upper)
    missing = sum(row.observation.outcome_value is None for row in rows)
    return MissingnessSensitivity(
        missing_decisions=missing,
        lower_effect=lower,
        upper_effect=upper,
        sign_stable=(lower > 0.0 or upper < 0.0 or lower == upper == 0.0),
    )
