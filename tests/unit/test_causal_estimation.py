# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Causal effect-estimation tests
"""Scheduled-look WCLS inference and fail-closed identification gates."""

from __future__ import annotations

import pytest

from fluctara.causal import (
    AnalysisGate,
    AssignedAction,
    DecisionVeto,
    EffectConclusion,
    ResultKind,
    estimate_effect,
    initial_policy_state,
    propose_assignment,
)
from fluctara.causal.integrity import (
    assignment_receipt_digest,
    observation_digest,
)
from tests.causal_support import decision_state, protocol, series


def test_prespecified_wcls_reports_benefit_and_intent_to_treat_adherence() -> None:
    causal_protocol = protocol()
    receipts, observations = series(
        causal_protocol,
        low_adherence=frozenset({1, 3}),
    )
    result = estimate_effect(causal_protocol, receipts, observations, 16)
    assert result.result_kind is ResultKind.ESTIMATED_CAUSAL_EXCURSION_EFFECT
    assert result.conclusion is EffectConclusion.BENEFIT
    assert result.estimate == pytest.approx(2.0)
    assert result.complete_outcomes == 16
    assert result.low_adherence_decisions == 2
    assert result.allocated_alpha == 0.025
    assert result.failed_gates == ()


def test_direction_and_uncertainty_remain_explicit() -> None:
    lower_is_better = protocol(higher_is_better=False)
    receipts, observations = series(lower_is_better, effect=-2.0)
    beneficial = estimate_effect(lower_is_better, receipts, observations, 16)
    assert beneficial.conclusion is EffectConclusion.BENEFIT

    null_protocol = protocol(protocol_id="null")
    null_receipts, null_observations = series(null_protocol, effect=0.0)
    null = estimate_effect(null_protocol, null_receipts, null_observations, 16)
    assert null.conclusion is EffectConclusion.NO_CLEAR_EFFECT
    assert null.confidence_lower == 0.0
    assert null.confidence_upper == 0.0


def test_bounded_missingness_can_make_the_conclusion_indeterminate() -> None:
    causal_protocol = protocol()
    receipts, observations = series(causal_protocol, missing=frozenset({2, 7}))
    result = estimate_effect(causal_protocol, receipts, observations, 16)
    assert result.result_kind is ResultKind.ESTIMATED_CAUSAL_EXCURSION_EFFECT
    assert result.conclusion is EffectConclusion.INDETERMINATE_UNDER_MISSINGNESS
    assert result.missingness_sensitivity is not None
    assert result.missingness_sensitivity.missing_decisions == 2
    assert not result.missingness_sensitivity.sign_stable


@pytest.mark.parametrize(
    ("look", "count", "missing", "timing", "contaminated", "gate"),
    [
        (12, 16, frozenset(), frozenset(), frozenset(), AnalysisGate.UNSCHEDULED_LOOK),
        (16, 8, frozenset(), frozenset(), frozenset(), AnalysisGate.INSUFFICIENT_DECISIONS),
        (
            16,
            16,
            frozenset(range(5)),
            frozenset(),
            frozenset(),
            AnalysisGate.MISSINGNESS_LIMIT_EXCEEDED,
        ),
        (
            8,
            8,
            frozenset(range(6)),
            frozenset(),
            frozenset(),
            AnalysisGate.INSUFFICIENT_DECISIONS,
        ),
        (16, 16, frozenset(), frozenset({0}), frozenset(), AnalysisGate.TIMING_UNQUALIFIED),
        (16, 16, frozenset(), frozenset(), frozenset({0}), AnalysisGate.CARRYOVER_CONTAMINATED),
    ],
)
def test_analysis_gates_fail_closed(
    look: int,
    count: int,
    missing: frozenset[int],
    timing: frozenset[int],
    contaminated: frozenset[int],
    gate: AnalysisGate,
) -> None:
    causal_protocol = protocol()
    receipts, observations = series(
        causal_protocol,
        count=count,
        missing=missing,
        timing_unqualified=timing,
        contaminated=contaminated,
    )
    result = estimate_effect(causal_protocol, receipts, observations, look)
    assert result.result_kind is ResultKind.UNAVAILABLE
    assert result.conclusion is EffectConclusion.UNAVAILABLE
    assert gate in result.failed_gates


def test_weight_and_positivity_diagnostics_fail_closed() -> None:
    weighted_protocol = protocol(
        baseline_probability=0.2,
        maximum_weight=1.0,
    )
    receipts, observations = series(weighted_protocol)
    weighted = estimate_effect(weighted_protocol, receipts, observations, 16)
    assert weighted.failed_gates == (AnalysisGate.EXCESSIVE_WEIGHT,)

    causal_protocol = protocol()
    receipts, observations = series(causal_protocol)
    drifted = receipts[0].model_copy(update={"intervention_probability": 0.1})
    drifted = drifted.model_copy(update={"receipt_sha256": assignment_receipt_digest(drifted)})
    rebound = observations[0].model_copy(
        update={"assignment_receipt_sha256": drifted.receipt_sha256}
    )
    rebound = rebound.model_copy(update={"observation_sha256": observation_digest(rebound)})
    result = estimate_effect(
        causal_protocol,
        (drifted, *receipts[1:]),
        (rebound, *observations[1:]),
        16,
    )
    assert AnalysisGate.POSITIVITY_VIOLATION in result.failed_gates


def test_sequence_and_integrity_failures_are_not_silently_analysed() -> None:
    causal_protocol = protocol()
    receipts, observations = series(causal_protocol)
    duplicate = estimate_effect(
        causal_protocol,
        (receipts[0], receipts[0], *receipts[2:]),
        observations,
        16,
    )
    assert AnalysisGate.RECEIPT_SEQUENCE_INVALID in duplicate.failed_gates
    absent = estimate_effect(causal_protocol, receipts, observations[:-1], 16)
    assert AnalysisGate.RECEIPT_SEQUENCE_INVALID in absent.failed_gates
    duplicate_observation = estimate_effect(
        causal_protocol,
        receipts,
        (observations[0], observations[0], *observations[2:]),
        16,
    )
    assert AnalysisGate.RECEIPT_SEQUENCE_INVALID in duplicate_observation.failed_gates
    with pytest.raises(ValueError, match="protocol digest mismatch"):
        estimate_effect(
            causal_protocol.model_copy(update={"version": 2}),
            receipts,
            observations,
            16,
        )
    with pytest.raises(ValueError, match="assignment receipt digest mismatch"):
        estimate_effect(
            causal_protocol,
            (receipts[0].model_copy(update={"decision_index": 99}), *receipts[1:]),
            observations,
            16,
        )
    with pytest.raises(ValueError, match="observation digest mismatch"):
        estimate_effect(
            causal_protocol,
            receipts,
            (observations[0].model_copy(update={"adherence": 0.2}), *observations[1:]),
            16,
        )
    other = protocol(protocol_id="different")
    other_receipts, other_observations = series(other)
    with pytest.raises(ValueError, match="assignment receipt belongs"):
        estimate_effect(causal_protocol, other_receipts, other_observations, 16)
    with pytest.raises(ValueError, match="observation belongs"):
        estimate_effect(causal_protocol, receipts, other_observations, 16)

    misbound = observations[0].model_copy(
        update={"assignment_receipt_sha256": receipts[1].receipt_sha256}
    )
    misbound = misbound.model_copy(update={"observation_sha256": observation_digest(misbound)})
    misbound_result = estimate_effect(
        causal_protocol,
        receipts,
        (misbound, *observations[1:]),
        16,
    )
    assert AnalysisGate.RECEIPT_SEQUENCE_INVALID in misbound_result.failed_gates


def test_semantically_incoherent_receipt_is_rejected_by_sequence_gate() -> None:
    causal_protocol = protocol()
    receipts, observations = series(causal_protocol)
    incoherent = receipts[0].model_copy(update={"vetoes": (DecisionVeto.UNAVAILABLE,)})
    incoherent = incoherent.model_copy(
        update={"receipt_sha256": assignment_receipt_digest(incoherent)}
    )
    rebound = observations[0].model_copy(
        update={"assignment_receipt_sha256": incoherent.receipt_sha256}
    )
    rebound = rebound.model_copy(update={"observation_sha256": observation_digest(rebound)})
    result = estimate_effect(
        causal_protocol,
        (incoherent, *receipts[1:]),
        (rebound, *observations[1:]),
        16,
    )
    assert AnalysisGate.RECEIPT_SEQUENCE_INVALID in result.failed_gates


@pytest.mark.parametrize(
    "changes",
    [
        {"action": AssignedAction.BASELINE},
        {"vetoes": ()},
        {"deterministic_draw": 0.5},
        {"intervention_probability": 0.1},
    ],
)
def test_ineligible_receipt_semantics_are_checked_before_analysis(
    changes: dict[str, object],
) -> None:
    causal_protocol = protocol()
    receipts, observations = series(causal_protocol)
    policy = initial_policy_state(causal_protocol)
    no_action = propose_assignment(
        causal_protocol,
        policy,
        decision_state(causal_protocol, 100, "4" * 64, available=False),
    )
    valid = estimate_effect(causal_protocol, (*receipts, no_action), observations, 16)
    assert valid.result_kind is ResultKind.ESTIMATED_CAUSAL_EXCURSION_EFFECT

    malformed = no_action.model_copy(update=changes)
    malformed = malformed.model_copy(
        update={"receipt_sha256": assignment_receipt_digest(malformed)}
    )
    result = estimate_effect(causal_protocol, (*receipts, malformed), observations, 16)
    assert AnalysisGate.RECEIPT_SEQUENCE_INVALID in result.failed_gates
