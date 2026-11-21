# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Closed-loop compatibility engine: rules, signatures and adaptations
"""The compatibility closed loop's rules, signature derivation and adaptation limits.

Rules trigger above, below or on a rate of change and respect their cooldown; the
signature is derived from the last ten seconds of samples, EEG bands included; the
loop limits adaptations per minute and by confidence, clamps parameters, and scores
each adaptation once its verification window has passed.
"""

from __future__ import annotations

import time

import pytest

from fluctara.closedloop.compat import (
    AdaptationConfidence,
    AdaptationDecision,
    AdaptationRule,
    BiometricSample,
    ClosedLoopCompatibilityOrchestrator,
    ConsciousnessSignature,
    LoopState,
)
from fluctara.closedloop.state_metrics import focus_from_bands


def _rule(condition: str, threshold: float, **fields: object) -> AdaptationRule:
    """Return a rule on ``stress_level`` with ``fields`` overriding its parameter change."""
    settings: dict[str, object] = {"parameter": "primary_frequency", "adjustment": -1.0}
    settings.update(fields)
    return AdaptationRule(
        rule_id=f"rule.{condition}",
        name=condition,
        trigger_metric="stress_level",
        condition=condition,
        threshold=threshold,
        parameter=str(settings["parameter"]),
        adjustment=float(str(settings["adjustment"])),
        adjustment_type=str(settings.get("adjustment_type", "absolute")),
        cooldown_sec=float(str(settings.get("cooldown_sec", 30.0))),
    )


def _signature(timestamp: float, **values: float) -> ConsciousnessSignature:
    """Return a signature at ``timestamp`` with the given state values."""
    signature = ConsciousnessSignature(timestamp=timestamp)
    for name, value in values.items():
        setattr(signature, name, value)
    return signature


def test_rules_trigger_below_and_on_a_rate_of_change() -> None:
    """Below-threshold and fast-changing metrics trigger; unknown history does not."""
    now = time.time()
    below = _rule("below", 0.4)
    assert below.evaluate(_signature(now, stress_level=0.1), None)[0] is True
    rate = _rule("change_rate", 0.05)
    previous = _signature(now - 2.0, stress_level=0.2)
    triggered, confidence = rate.evaluate(_signature(now, stress_level=0.8), previous)
    assert triggered is True and confidence == pytest.approx(1.0)
    still = _rule("change_rate", 0.05)
    assert still.evaluate(_signature(now, stress_level=0.8), _signature(now, stress_level=0.2)) == (
        False,
        0.0,
    )
    unknown = _rule("change_rate", 0.05)
    unknown.trigger_metric = "eeg_alpha"
    current = _signature(now)
    current.components["eeg_alpha"] = 0.5
    assert unknown.evaluate(current, _signature(now - 1.0)) == (False, 0.0)


def test_a_rule_in_its_cooldown_stays_silent() -> None:
    """Right after triggering, a rule does not trigger again within its cooldown."""
    rule = _rule("above", 0.5)
    now = time.time()
    assert rule.evaluate(_signature(now, stress_level=0.9), None)[0] is True
    assert rule.evaluate(_signature(now, stress_level=0.9), None) == (False, 0.0)


def test_loop_lifecycle_rules_metrics_and_history() -> None:
    """A running loop cannot start again, an idle one ignores samples, and reports read back."""
    loop = ClosedLoopCompatibilityOrchestrator()
    assert loop.ingest_biometric(BiometricSample(timestamp=time.time(), heart_rate=60.0)) is None
    assert loop.start() is True
    assert loop.start() is False
    assert {rule["rule_id"] for rule in loop.get_rules()} >= {
        "stress_high_reduce_freq",
        "coherence_low_boost",
    }
    applied = loop.apply_external_parameters(
        {"primary_frequency": 6.0},
        source="external",
        trigger_metric="stress_level",
        trigger_value=0.9,
        trigger_threshold=0.7,
        confidence_score=0.9,
        expected_effect="calmer",
    )
    assert len(applied) == 1
    assert loop.get_metrics()["avg_adaptation_confidence"] == pytest.approx(0.9)
    assert [item["parameter"] for item in loop.get_adaptation_history()] == ["primary_frequency"]


def test_external_parameters_start_the_loop_clamp_and_skip() -> None:
    """External updates start an idle loop, clamp amplitude, skip unknown or unchanged values."""
    loop = ClosedLoopCompatibilityOrchestrator()
    current = loop.parameters.primary_frequency
    applied = loop.apply_external_parameters(
        {
            "amplitude": 5.0,
            "unknown_knob": 1.0,
            "primary_frequency": current,
            "secondary_frequency": None,
        },
        source="external",
        trigger_metric="arousal_level",
        trigger_value=0.2,
        trigger_threshold=0.3,
        confidence_score=0.6,
        expected_effect="louder",
    )
    assert loop.state is LoopState.RUNNING or loop.state is LoopState.CALIBRATING
    assert [(item["parameter"], item["target_value"]) for item in applied] == [("amplitude", 1.0)]


def test_signatures_come_from_recent_samples_with_eeg_bands_and_flow() -> None:
    """Old samples give an empty signature; EEG bands set focus and flow, with and without gamma."""
    loop = ClosedLoopCompatibilityOrchestrator()
    loop.start()
    loop.biometric_buffer.append(BiometricSample(timestamp=time.time() - 60.0, heart_rate=70.0))
    assert loop._compute_signature().components == {}

    alpha, theta = next(
        (a / 10, t / 10)
        for a in range(1, 10)
        for t in range(1, 10)
        if focus_from_bands(a / 10, t / 10) > 0.6
    )
    for gamma in (0.5, None):
        loop.biometric_buffer.clear()
        loop.biometric_buffer.append(
            BiometricSample(
                timestamp=time.time(),
                eeg_alpha=alpha,
                eeg_theta=theta,
                eeg_beta=0.2,
                eeg_gamma=gamma,
            )
        )
        signature = loop._compute_signature()
        assert signature.components["eeg_beta"] == pytest.approx(0.2)
        assert signature.focus_index > 0.6
        expected = (
            0.7 + (signature.focus_index - 0.6) * 0.5
            if gamma
            else 0.4 + signature.focus_index * 0.3
        )
        assert signature.flow_probability == pytest.approx(expected)


def test_adaptations_respect_the_rate_limit_confidence_and_clamps() -> None:
    """A full minute, a weak trigger and out-of-range targets are each held back or clamped."""
    loop = ClosedLoopCompatibilityOrchestrator(max_adaptations_per_minute=1)
    loop.state = LoopState.RUNNING
    loop.rules = [_rule("above", 0.5)]
    loop.adaptations_this_minute = [time.time()]
    loop._check_adaptations(_signature(time.time(), stress_level=0.9))
    assert not loop.adaptation_history

    weak = ClosedLoopCompatibilityOrchestrator()
    weak.state = LoopState.RUNNING
    weak.rules = [_rule("above", 0.5)]
    weak._check_adaptations(_signature(time.time(), stress_level=0.51))
    assert not weak.adaptation_history

    for rule, parameter, expected in (
        (_rule("above", 0.5, adjustment=7.83, adjustment_type="set"), "primary_frequency", 7.83),
        (
            _rule("above", 0.5, parameter="amplitude", adjustment=5.0, adjustment_type="relative"),
            "amplitude",
            1.0,
        ),
    ):
        loop = ClosedLoopCompatibilityOrchestrator()
        loop.state = LoopState.RUNNING
        loop.rules = [rule]
        loop._check_adaptations(_signature(time.time(), stress_level=0.95))
        assert getattr(loop.parameters, parameter) == pytest.approx(expected)


def _due(**fields: object) -> AdaptationDecision:
    """Return a decision whose verification window has already passed."""
    decision = AdaptationDecision(
        timestamp=time.time() - 60.0,
        decision_id="d",
        parameter="primary_frequency",
        current_value=10.0,
        target_value=8.0,
        change_amount=-2.0,
        trigger_metric="stress_level",
        trigger_value=0.0,
        trigger_threshold=0.7,
        rule_id="r",
        confidence=AdaptationConfidence.HIGH,
        confidence_score=0.9,
        expected_effect="",
        expected_magnitude=0.2,
        verification_metric="stress_level",
        expected_direction=-1,
    )
    for name, value in fields.items():
        setattr(decision, name, value)
    return decision


def test_verification_handles_missing_metrics_and_flat_expectations() -> None:
    """A metric the signature lacks is unavailable; a flat expectation scores partial effect."""
    loop = ClosedLoopCompatibilityOrchestrator()
    missing = _due(verification_metric="eeg_alpha")
    flat = _due()
    loop.pending_verifications.extend([missing, flat])
    loop._verify_pending_adaptations(_signature(time.time(), stress_level=0.3))
    assert missing.verification_result == "metric_unavailable"
    assert (flat.verification_result, flat.effectiveness_score) == ("partially_effective", 0.5)
    assert loop.pending_verifications == []


@pytest.mark.parametrize(
    ("score", "level"),
    [
        (0.9, AdaptationConfidence.HIGH),
        (0.6, AdaptationConfidence.MEDIUM),
        (0.3, AdaptationConfidence.LOW),
        (0.0, AdaptationConfidence.UNCERTAIN),
    ],
)
def test_confidence_scores_map_to_levels(score: float, level: AdaptationConfidence) -> None:
    """Scores above 0.8, 0.5 and 0 map to high, medium and low; zero is uncertain."""
    assert ClosedLoopCompatibilityOrchestrator._confidence_level(score) is level


def test_rate_rules_need_history_and_a_fast_enough_change() -> None:
    """Without a previous signature, or with a slow change, a rate rule stays silent."""
    now = time.time()
    assert _rule("change_rate", 0.05).evaluate(_signature(now, stress_level=0.8), None) == (
        False,
        0.0,
    )
    slow = _rule("change_rate", 0.5)
    assert slow.evaluate(
        _signature(now, stress_level=0.3), _signature(now - 10.0, stress_level=0.2)
    ) == (False, 0.0)


def test_other_parameters_pass_unclamped_and_verification_can_be_off() -> None:
    """A non-frequency parameter is not clamped; without verification nothing is left pending."""
    loop = ClosedLoopCompatibilityOrchestrator(verification_enabled=False)
    applied = loop.apply_external_parameters(
        {"pan": -0.5},
        source="external",
        trigger_metric="stress_level",
        trigger_value=0.2,
        trigger_threshold=0.7,
        confidence_score=0.4,
        expected_effect="move",
    )
    assert [(item["parameter"], item["target_value"]) for item in applied] == [("pan", -0.5)]
    assert loop.pending_verifications == []
    loop.state = LoopState.RUNNING
    loop.rules = [_rule("above", 0.5, parameter="layer_intensity", adjustment=0.25)]
    loop._check_adaptations(_signature(time.time(), stress_level=0.95))
    assert loop.parameters.layer_intensity == pytest.approx(1.25)


def test_calibration_without_hrv_keeps_a_neutral_baseline_and_due_checks_wait() -> None:
    """Thirty samples without HRV finish calibration; a decision still in its window waits."""
    loop = ClosedLoopCompatibilityOrchestrator()
    loop.start()
    for _ in range(30):
        loop.ingest_biometric(BiometricSample(timestamp=time.time(), heart_rate=62.0))
    assert loop.state is LoopState.RUNNING
    assert loop.baseline_signature is not None and loop.baseline_signature.stress_level == 0.5
    fresh = _due(timestamp=time.time())
    loop.pending_verifications = [fresh]
    loop._verify_pending_adaptations(_signature(time.time(), stress_level=0.3))
    assert loop.pending_verifications == [fresh]
