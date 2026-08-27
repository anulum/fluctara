# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Prespecified causal excursion-effect estimation
"""WCLS estimation with scheduled-look and identification gates.

The implementation follows the weighted-and-centred least-squares construction
used for micro-randomised trials. Stabilised weights target the frozen centring
distribution; uncertainty uses a Newey-West sandwich with the protocol lag.
"""

from __future__ import annotations

from statistics import NormalDist

from fluctara.causal.analysis_data import AnalysisRow, prepare_analysis_rows
from fluctara.causal.contracts import (
    AssignedAction,
    AssignmentReceipt,
    CausalProtocol,
    ProximalObservation,
)
from fluctara.causal.native import KernelEstimate, wcls_constant_effect
from fluctara.causal.results import (
    AnalysisGate,
    EffectConclusion,
    EffectEstimate,
    ResultKind,
)
from fluctara.causal.sensitivity import assess_missingness


def _kernel_estimate(protocol: CausalProtocol, rows: tuple[AnalysisRow, ...]) -> KernelEstimate:
    complete = tuple(row for row in rows if row.observation.outcome_value is not None)
    return wcls_constant_effect(
        tuple(row.receipt.action is AssignedAction.INTERVENTION for row in complete),
        tuple(row.receipt.intervention_probability for row in complete),
        tuple(
            row.observation.outcome_value
            for row in complete
            if row.observation.outcome_value is not None
        ),
        centring_probability=protocol.centring_probability,
        hac_lag=protocol.hac_lag,
    )


def _unavailable(
    protocol: CausalProtocol,
    analysis_look: int,
    rows: tuple[AnalysisRow, ...],
    gates: tuple[AnalysisGate, ...],
) -> EffectEstimate:
    complete = sum(row.observation.outcome_value is not None for row in rows)
    missing = len(rows) - complete
    return EffectEstimate(
        protocol_sha256=protocol.protocol_sha256,
        result_kind=ResultKind.UNAVAILABLE,
        conclusion=EffectConclusion.UNAVAILABLE,
        analysis_look=analysis_look,
        eligible_randomised_decisions=len(rows),
        complete_outcomes=complete,
        missing_outcomes=missing,
        low_adherence_decisions=sum(
            row.observation.adherence < protocol.minimum_adherence for row in rows
        ),
        failed_gates=gates,
    )


def _conclusion(
    protocol: CausalProtocol,
    estimate: KernelEstimate,
    confidence_lower: float,
    confidence_upper: float,
    sign_stable: bool,
) -> EffectConclusion:
    if not sign_stable:
        return EffectConclusion.INDETERMINATE_UNDER_MISSINGNESS
    if confidence_lower <= 0.0 <= confidence_upper:
        return EffectConclusion.NO_CLEAR_EFFECT
    raw_benefit = estimate.effect > 0.0 if protocol.higher_is_better else estimate.effect < 0.0
    return EffectConclusion.BENEFIT if raw_benefit else EffectConclusion.HARM


def estimate_effect(
    protocol: CausalProtocol,
    receipts: tuple[AssignmentReceipt, ...],
    observations: tuple[ProximalObservation, ...],
    analysis_look: int,
) -> EffectEstimate:
    """Estimate the frozen marginal proximal causal excursion effect.

    Unscheduled looks and breached integrity, positivity, timing, carryover,
    weight, or missingness conditions return ``unavailable`` rather than a
    causal label.
    """

    rows, preparation_gates = prepare_analysis_rows(protocol, receipts, observations, analysis_look)
    gates = list(preparation_gates)
    if analysis_look not in protocol.analysis_looks:
        gates.append(AnalysisGate.UNSCHEDULED_LOOK)
    complete = tuple(row for row in rows if row.observation.outcome_value is not None)
    missing = len(rows) - len(complete)
    if len(complete) < 3:
        gates.append(AnalysisGate.INSUFFICIENT_DECISIONS)
    if len({row.receipt.action for row in complete}) < 2:
        gates.append(AnalysisGate.TREATMENT_VARIATION_ABSENT)
    if rows and missing / len(rows) > protocol.maximum_missing_fraction:
        gates.append(AnalysisGate.MISSINGNESS_LIMIT_EXCEEDED)
    if any(not row.observation.timing_qualified for row in rows):
        gates.append(AnalysisGate.TIMING_UNQUALIFIED)
    if any(row.observation.carryover_contaminated for row in rows):
        gates.append(AnalysisGate.CARRYOVER_CONTAMINATED)
    if any(
        not protocol.minimum_probability
        <= row.receipt.intervention_probability
        <= protocol.maximum_probability
        for row in rows
    ):
        gates.append(AnalysisGate.POSITIVITY_VIOLATION)
    gates = list(dict.fromkeys(gates))
    if gates:
        return _unavailable(protocol, analysis_look, rows, tuple(gates))

    estimate = _kernel_estimate(protocol, rows)
    if estimate.maximum_weight > protocol.maximum_weight:
        return _unavailable(
            protocol,
            analysis_look,
            rows,
            (AnalysisGate.EXCESSIVE_WEIGHT,),
        )
    sensitivity = assess_missingness(protocol, receipts, observations, analysis_look)
    allocated_alpha = protocol.familywise_alpha / len(protocol.analysis_looks)
    critical = NormalDist().inv_cdf(1.0 - allocated_alpha / 2.0)
    confidence_lower = estimate.effect - critical * estimate.standard_error
    confidence_upper = estimate.effect + critical * estimate.standard_error
    conclusion = _conclusion(
        protocol,
        estimate,
        confidence_lower,
        confidence_upper,
        sensitivity.sign_stable,
    )
    return EffectEstimate(
        protocol_sha256=protocol.protocol_sha256,
        result_kind=ResultKind.ESTIMATED_CAUSAL_EXCURSION_EFFECT,
        conclusion=conclusion,
        analysis_look=analysis_look,
        eligible_randomised_decisions=len(rows),
        complete_outcomes=len(complete),
        missing_outcomes=missing,
        low_adherence_decisions=sum(
            row.observation.adherence < protocol.minimum_adherence for row in rows
        ),
        estimate=estimate.effect,
        standard_error=estimate.standard_error,
        confidence_lower=confidence_lower,
        confidence_upper=confidence_upper,
        allocated_alpha=allocated_alpha,
        minimum_propensity=estimate.minimum_propensity,
        maximum_propensity=estimate.maximum_propensity,
        maximum_observed_weight=estimate.maximum_weight,
        missingness_sensitivity=sensitivity,
        failed_gates=(),
    )
