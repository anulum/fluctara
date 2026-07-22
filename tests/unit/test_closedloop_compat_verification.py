# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Test Closedloop Compat Verification

"""Adaptation-verification direction in the closed-loop compatibility orchestrator.

Regression cover for the bug where ``expected_direction`` was derived from
``expected_magnitude`` (an ``abs(...)`` value, hence always +1): every reduce
rule then scored a genuine improvement — a falling stress or arousal — as
"ineffective" and counted it as a failed adaptation.
"""

from __future__ import annotations

import time
from typing import Any, cast

from fluctara.closedloop.compat import (
    AdaptationConfidence,
    AdaptationDecision,
    ClosedLoopCompatibilityOrchestrator,
    ConsciousnessSignature,
    EntrainmentParameters,
    LoopState,
)


def _run_verification(
    *,
    expected_direction: int,
    trigger_value: float,
    metric_now: float,
    metric: str = "stress_level",
) -> AdaptationDecision:
    """Place one already-due decision and run verification against a signature."""
    orch = ClosedLoopCompatibilityOrchestrator()
    orch.state = LoopState.RUNNING
    decision = AdaptationDecision(
        timestamp=time.time() - 60.0,  # verification window (30 s) already elapsed
        decision_id="d",
        parameter="primary_frequency",
        current_value=10.0,
        target_value=8.0,
        change_amount=-2.0,
        trigger_metric=metric,
        trigger_value=trigger_value,
        trigger_threshold=0.7,
        rule_id="r",
        confidence=AdaptationConfidence.HIGH,
        confidence_score=0.9,
        expected_effect="",
        expected_magnitude=abs(-2.0) / 10.0,
        verification_metric=metric,
        expected_direction=expected_direction,
    )
    orch.pending_verifications.append(decision)
    signature = ConsciousnessSignature(
        timestamp=time.time(), **cast("dict[str, Any]", {metric: metric_now})
    )
    orch._verify_pending_adaptations(signature)
    return decision


def test_reduce_rule_scores_a_real_drop_as_effective() -> None:
    # stress fell 0.8 -> 0.5 exactly as a reduce rule intends.
    decision = _run_verification(expected_direction=-1, trigger_value=0.8, metric_now=0.5)
    assert decision.verification_result == "effective"
    assert decision.effectiveness_score == 1.0


def test_reduce_rule_scores_a_rise_as_ineffective() -> None:
    # stress rose 0.8 -> 0.95 — the adaptation did not help.
    decision = _run_verification(expected_direction=-1, trigger_value=0.8, metric_now=0.95)
    assert decision.verification_result == "ineffective"
    assert decision.effectiveness_score == 0.0


def test_boost_rule_scores_a_real_rise_as_effective() -> None:
    decision = _run_verification(
        expected_direction=1, trigger_value=0.3, metric_now=0.6, metric="coherence_index"
    )
    assert decision.verification_result == "effective"


def test_boost_rule_scores_a_drop_as_ineffective() -> None:
    decision = _run_verification(
        expected_direction=1, trigger_value=0.6, metric_now=0.3, metric="coherence_index"
    )
    assert decision.verification_result == "ineffective"


def test_default_rules_carry_correct_verification_directions() -> None:
    orch = ClosedLoopCompatibilityOrchestrator()
    directions = {r.rule_id: r.expected_direction for r in orch.rules}
    # "reduce" rules must expect their metric to fall.
    assert directions["stress_high_reduce_freq"] == -1
    assert directions["arousal_high_calm"] == -1
    # boost / deepen rules must expect their metric to rise (relaxation_deepen
    # triggers on being *above* threshold yet still wants the metric higher).
    assert directions["coherence_low_boost"] == 1
    assert directions["relaxation_deepen"] == 1
    assert directions["hrv_low_coherence"] == 1


def test_clone_preserves_expected_direction() -> None:
    orch = ClosedLoopCompatibilityOrchestrator()
    source = next(r for r in orch.DEFAULT_RULES if r.rule_id == "stress_high_reduce_freq")
    clone = orch._clone_rule(source)
    assert clone.expected_direction == source.expected_direction == -1


def test_check_adaptations_propagates_rule_direction_to_decision() -> None:
    # A high-stress signature triggers stress_high_reduce_freq; the emitted
    # decision must carry that rule's expected_direction (-1) for verification.
    orch = ClosedLoopCompatibilityOrchestrator()
    orch.state = LoopState.RUNNING
    # Only stress breaches its threshold; the other metrics sit in non-triggering
    # ranges so stress_high_reduce_freq is the sole (and thus top) trigger.
    signature = ConsciousnessSignature(
        timestamp=time.time(),
        stress_level=0.95,
        coherence_index=0.6,
        focus_index=0.6,
        arousal_level=0.5,
        relaxation_index=0.5,
        data_quality=1.0,
    )
    orch._check_adaptations(signature)
    assert orch.adaptation_history, "a high-stress signature should trigger an adaptation"
    decision = orch.adaptation_history[-1]
    assert decision.rule_id == "stress_high_reduce_freq"
    assert decision.expected_direction == -1


def test_external_parameters_infer_direction_from_threshold_breach() -> None:
    orch = ClosedLoopCompatibilityOrchestrator()
    orch.start(EntrainmentParameters(primary_frequency=10.0))
    # Breach above threshold → the metric should be driven back down (-1).
    applied = orch.apply_external_parameters(
        {"primary_frequency": 8.0},
        source="rule_engine",
        trigger_metric="stress_level",
        trigger_value=0.9,
        trigger_threshold=0.7,
        confidence_score=0.8,
        expected_effect="calm",
    )
    assert applied
    assert orch.pending_verifications[-1].expected_direction == -1

    # Breach below threshold → drive the metric up (+1).
    applied_up = orch.apply_external_parameters(
        {"secondary_frequency": 14.0},
        source="rule_engine",
        trigger_metric="focus_index",
        trigger_value=0.2,
        trigger_threshold=0.4,
        confidence_score=0.8,
        expected_effect="focus",
    )
    assert applied_up
    assert orch.pending_verifications[-1].expected_direction == 1
