# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Prespecified descriptive analysis for personal A/B comparisons
"""Complete-period summaries and an exact paired randomisation test.

The exact p-value is a diagnostic attached to a within-person descriptive
comparison. It is not a clinical, therapeutic, or population efficacy claim.
"""

from __future__ import annotations

import random
from bisect import bisect_left
from collections.abc import Iterable
from statistics import mean

from fluctara.contracts.self_tracking_results import (
    ConditionSummary,
    PeriodObservation,
    StudyAnalysisV2,
    TypeICalibration,
)
from fluctara.contracts.self_tracking_study import (
    ConditionCode,
    PeriodPhase,
    StudyProtocol,
)


def _mean(values: Iterable[float]) -> float | None:
    """Average finite condition observations without an overflowing intermediate sum."""
    items = tuple(values)
    return mean(items) if items else None


def _integer_contrasts(
    pairs: Iterable[tuple[float, float]],
) -> tuple[tuple[int, ...], int]:
    """Subtract paired binary64 endpoints using one exact dyadic denominator."""
    ratios = tuple((a.as_integer_ratio(), b.as_integer_ratio()) for a, b in pairs)
    denominator = max((d for pair in ratios for _, d in pair), default=1)
    contrasts = tuple(
        b * (denominator // b_denom) - a * (denominator // a_denom)
        for (a, a_denom), (b, b_denom) in ratios
    )
    return contrasts, denominator


def _absolute_signed_sums(contrasts: tuple[int, ...]) -> list[int]:
    """Enumerate absolute signed sums with assignment multiplicity, including zeros."""
    sums = [0]
    for contrast in contrasts:
        sums = [subtotal + value for subtotal in sums for value in (-contrast, contrast)]
    return [abs(value) for value in sums]


def _exact_sign_flip_p_value(contrasts: tuple[int, ...]) -> float | None:
    """Count the observed absolute sum and every exact tie in the null tail."""
    if len(contrasts) < 2:
        return None
    observed = abs(sum(contrasts))
    statistics = _absolute_signed_sums(contrasts)
    return sum(value >= observed for value in statistics) / len(statistics)


def _mean_difference(contrasts: tuple[int, ...], denominator: int) -> float | None:
    """Return the descriptive mean when the final result is representable."""
    if not contrasts:
        return None
    try:
        return sum(contrasts) / (denominator * len(contrasts))
    except OverflowError:
        return None


def _condition_summary(
    condition: ConditionCode,
    protocol: StudyProtocol,
    observations: dict[int, PeriodObservation],
) -> ConditionSummary:
    plans = tuple(item for item in protocol.schedule if item.condition is condition)
    observed = tuple(
        item
        for plan in plans
        if (item := observations.get(plan.period_index)) is not None
        and item.outcome_value is not None
    )
    return ConditionSummary(
        condition=condition,
        observed_periods=len(observed),
        missing_periods=sum(
            item is not None and item.outcome_value is None
            for plan in plans
            if (item := observations.get(plan.period_index)) is not None
        )
        + sum(plan.period_index not in observations for plan in plans),
        low_adherence_periods=sum(item.adherence < protocol.minimum_adherence for item in observed),
        mean=_mean(
            item.outcome_value
            for item in observed
            if item.adherence >= protocol.minimum_adherence and item.outcome_value is not None
        ),
    )


def analyse_study(
    protocol: StudyProtocol,
    recorded: Iterable[PeriodObservation],
) -> StudyAnalysisV2:
    """Apply the frozen complete-period analysis without outcome substitution."""

    observations = {item.period_index: item for item in recorded}
    by_cycle: dict[int, dict[ConditionCode, float]] = {}
    for plan in protocol.schedule:
        if plan.phase is not PeriodPhase.INTERVENTION or plan.cycle_index is None:
            continue
        observation = observations.get(plan.period_index)
        if (
            observation is None
            or observation.outcome_value is None
            or observation.adherence < protocol.minimum_adherence
            # A double-blind period's arm is unknown until the allocation is revealed.
            or plan.condition is ConditionCode.CONCEALED
        ):
            continue
        condition = plan.condition
        assert condition is ConditionCode.A or condition is ConditionCode.B
        by_cycle.setdefault(plan.cycle_index, {})[condition] = observation.outcome_value
    contrasts, denominator = _integer_contrasts(
        (values[ConditionCode.A], values[ConditionCode.B])
        for _, values in sorted(by_cycle.items())
        if ConditionCode.A in values and ConditionCode.B in values
    )
    difference = _mean_difference(contrasts, denominator)
    carryover = (
        f"{protocol.washout_days} washout day(s) between intervention periods; "
        f"the first {protocol.early_measurement_exclusion_days} day(s) of each intervention "
        "are excluded by protocol. Residual carryover is not estimated."
    )
    limitations: tuple[str, ...] = (
        "Single-person results may not generalise to anyone else.",
        "Open-label self-administration cannot separate expectancy or time effects.",
        "The comparison is descriptive and does not establish causality or efficacy.",
        "Residual carryover, autocorrelation, and unmeasured context may remain.",
    )
    if contrasts and difference is None:
        limitations += ("The paired mean difference is outside the finite binary64 range.",)
    return StudyAnalysisV2(
        study_id=protocol.study_id,
        protocol_sha256=protocol.protocol_sha256,
        primary_outcome_id=protocol.outcome_registry.primary_outcome_id,
        unit=protocol.outcome_registry.unit,
        status="descriptive_complete" if contrasts else "insufficient_data",
        condition_a=_condition_summary(ConditionCode.A, protocol, observations),
        condition_b=_condition_summary(ConditionCode.B, protocol, observations),
        mean_difference_b_minus_a=difference,
        exact_randomization_p_value=_exact_sign_flip_p_value(contrasts),
        analyzable_cycles=len(contrasts),
        carryover_handling=carryover,
        missingness_handling="prespecified_complete_periods_only",
        claim_ceiling="within_person_descriptive_comparison",
        limitations=limitations,
        calculation_version="sign_flip_binary64_v2",
    )


def calibrate_type_i_error(
    cycles: int,
    *,
    alpha: float = 0.05,
    null_series: int = 64,
) -> TypeICalibration:
    """Enumerate assignments over deterministic autocorrelated null trajectories."""

    if not 2 <= cycles <= 8:
        raise ValueError("cycles must be between 2 and 8")
    if not 0.0 < alpha < 1.0:
        raise ValueError("alpha must be between zero and one")
    if null_series < 1:
        raise ValueError("null_series must be positive")
    assignments = 1 << cycles
    rejected = 0
    total = null_series * assignments
    for series_index in range(null_series):
        generator = random.Random(10_000 + series_index)
        previous = 0.0
        trajectory: list[float] = []
        for _ in range(cycles * 2):
            previous = 0.65 * previous + generator.gauss(0.0, 1.0)
            trajectory.append(previous)
        contrasts, _ = _integer_contrasts(zip(trajectory[::2], trajectory[1::2], strict=True))
        statistics = sorted(_absolute_signed_sums(contrasts))
        rejected += sum(
            (assignments - bisect_left(statistics, value)) / assignments <= alpha
            for value in statistics
        )
    rate = rejected / total
    return TypeICalibration(
        cycles=cycles,
        alpha=alpha,
        null_series=null_series,
        assignments_per_series=assignments,
        empirical_rejection_rate=rate,
        passes=rate <= alpha + 1.0 / assignments,
    )
