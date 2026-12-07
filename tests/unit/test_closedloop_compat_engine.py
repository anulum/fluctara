# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Closed-loop compatibility engine driven by biometric streams
"""The compatibility closed loop driven only through its public loop surface.

Each scenario starts the loop, calibrates it on thirty calm samples and then feeds
the sample stream a wearable would send. The loop's clock is replaced by a manual
clock so cooldowns, the per-minute limit and verification windows can elapse; the
default rules, signature derivation and verification run unchanged.
"""

from __future__ import annotations

from typing import Any

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import Session

from fluctara.closedloop.compat import (
    AdaptationRule,
    BiometricSample,
    ClosedLoopCompatibilityOrchestrator,
    ConsciousnessSignature,
    LoopState,
    create_closedloop_compat_orchestrator,
    forget_closed_loop,
)
from fluctara.closedloop.state_metrics import focus_from_bands

CALM: dict[str, float] = {"heart_rate": 70.0, "hrv_rmssd": 35.0, "coherence": 0.6}
"""Arousal 0.5, stress 0.3, relaxation 0.58, coherence 0.6: no default rule triggers."""


class _Clock:
    """Manual wall clock standing in for the loop module's ``time``."""

    def __init__(self) -> None:
        self.now = 1_795_000_000.0

    def time(self) -> float:
        """Return the current manual time."""
        return self.now


@pytest.fixture
def clock(monkeypatch: pytest.MonkeyPatch) -> _Clock:
    """Give the loop module a manual clock."""
    manual = _Clock()
    monkeypatch.setattr("fluctara.closedloop.compat.time", manual)
    return manual


def _feed(
    loop: ClosedLoopCompatibilityOrchestrator, clock: _Clock, **values: Any
) -> ConsciousnessSignature:
    """Ingest one calm sample at the current time, overridden by ``values``."""
    fields = {**CALM, **values}
    signature = loop.ingest_biometric(
        BiometricSample(timestamp=clock.now, **{k: v for k, v in fields.items() if v is not None})
    )
    assert signature is not None
    return signature


def _calibrated(clock: _Clock, **options: Any) -> ClosedLoopCompatibilityOrchestrator:
    """Start a loop, calibrate it on thirty calm samples, and let them leave the window."""
    loop = ClosedLoopCompatibilityOrchestrator(**options)
    assert loop.start() is True
    for _ in range(30):
        _feed(loop, clock)
        clock.now += 0.1
    assert loop.state is LoopState.RUNNING
    assert loop.get_adaptation_history() == []
    clock.now += 11.0
    return loop


def _targets(loop: ClosedLoopCompatibilityOrchestrator) -> list[tuple[str, str, float]]:
    """Return (rule, parameter, target) for every adaptation the loop made."""
    return [
        (item["rule_id"], item["parameter"], item["target_value"])
        for item in loop.get_adaptation_history(limit=100)
    ]


def test_calibration_sets_a_baseline_and_a_calm_stream_changes_nothing(clock: _Clock) -> None:
    """Calm samples calibrate the loop; afterwards they trigger no rule and show recovery."""
    loop = _calibrated(clock)
    signature = _feed(loop, clock)
    assert signature.stress_level == pytest.approx(0.3)
    assert signature.arousal_level == 0.5
    assert signature.recovery_state == pytest.approx(1.0 - 0.3 / (1.0 - 35.0 / 60.0))
    assert loop.get_adaptation_history() == []
    assert loop.get_metrics()["total_samples"] == 31

    without_hrv = ClosedLoopCompatibilityOrchestrator()
    without_hrv.start()
    for _ in range(30):
        _feed(without_hrv, clock, hrv_rmssd=None)
    assert without_hrv.state is LoopState.RUNNING
    assert without_hrv.baseline_signature is not None
    assert without_hrv.baseline_signature.stress_level == 0.5


def test_low_hrv_starts_the_coherence_protocol_and_the_minute_limit_holds_the_next_rule(
    clock: _Clock,
) -> None:
    """The strongest rule wins; within the minute a second rule waits; its turn comes after."""
    loop = _calibrated(clock, max_adaptations_per_minute=1)
    _feed(loop, clock, hrv_rmssd=5.0)
    assert _targets(loop) == [("hrv_low_coherence", "primary_frequency", 0.1)]
    assert loop.get_adaptation_history()[0]["confidence"] == "high"

    clock.now += 12.0
    _feed(loop, clock, coherence=0.05)
    assert len(_targets(loop)) == 1
    assert loop.pending_verifications != []

    clock.now += 50.0
    _feed(loop, clock, coherence=0.05)
    assert _targets(loop)[1] == ("coherence_low_boost", "primary_frequency", 7.83)
    first = loop.get_adaptation_history()[0]
    assert (first["verified"], first["verification_result"]) == (True, "effective")
    assert loop.get_metrics()["successful_adaptations"] == 1


def test_weak_or_low_quality_triggers_do_not_adapt(clock: _Clock) -> None:
    """A barely high arousal or a stressed reading of poor quality stays below confidence."""
    loop = _calibrated(clock)
    _feed(loop, clock, heart_rate=110.0)
    clock.now += 11.0
    _feed(loop, clock, hrv_rmssd=5.0, quality_score=0.3)
    assert loop.get_adaptation_history() == []


def test_relaxation_deepens_step_by_step_down_to_the_frequency_floor(clock: _Clock) -> None:
    """Deep relaxation lowers the beat 1.5 Hz per cooldown until the 0.1 Hz floor holds it."""
    loop = _calibrated(clock)
    for _ in range(7):
        _feed(loop, clock, hrv_rmssd=60.0)
        clock.now += 91.0
    assert [target for _, _, target in _targets(loop)] == pytest.approx(
        [8.5, 7.0, 5.5, 4.0, 2.5, 1.0, 0.1]
    )
    history = loop.get_adaptation_history()
    assert {item["rule_id"] for item in history} == {"relaxation_deepen"}
    assert [item["verification_result"] for item in history[:-1]] == ["ineffective"] * 6
    assert loop.get_metrics()["failed_adaptations"] == 6


def test_signatures_come_from_recent_samples_with_eeg_bands_and_flow(clock: _Clock) -> None:
    """A stale sample gives an empty signature; EEG bands give focus and flow, gamma or not."""
    loop = ClosedLoopCompatibilityOrchestrator()
    loop.start()
    stale = loop.ingest_biometric(BiometricSample(timestamp=clock.now - 60.0, heart_rate=70.0))
    assert stale is not None and stale.components == {}

    alpha, theta = next(
        (a / 10, t / 10)
        for a in range(1, 10)
        for t in range(1, 10)
        if focus_from_bands(a / 10, t / 10) > 0.6
    )
    for gamma in (0.5, None):
        fresh = ClosedLoopCompatibilityOrchestrator()
        fresh.start()
        sample = BiometricSample(
            timestamp=clock.now, eeg_alpha=alpha, eeg_theta=theta, eeg_beta=0.2, eeg_gamma=gamma
        )
        signature = fresh.ingest_biometric(sample)
        assert signature is not None
        assert signature.components["eeg_beta"] == pytest.approx(0.2)
        assert signature.focus_index > 0.6
        expected = (
            0.7 + (signature.focus_index - 0.6) * 0.5
            if gamma
            else 0.4 + signature.focus_index * 0.3
        )
        assert signature.flow_probability == pytest.approx(expected)


def test_flow_gets_a_gamma_overlay(clock: _Clock) -> None:
    """Focused EEG with gamma reads as flow, and the loop adds a 40 Hz secondary beat."""
    loop = _calibrated(clock)
    _feed(loop, clock, eeg_alpha=0.9, eeg_theta=0.4, eeg_gamma=0.5)
    assert _targets(loop) == [("flow_maintain", "secondary_frequency", 40.0)]


def test_verification_reports_a_lost_metric_and_a_flat_expectation(clock: _Clock) -> None:
    """A vanished HRV strap leaves its check unavailable; a zero-focus start scores half."""
    strap = _calibrated(clock)
    _feed(strap, clock, hrv_rmssd=5.0)
    clock.now += 31.0
    _feed(strap, clock, hrv_rmssd=None)
    assert strap.get_adaptation_history()[0]["verification_result"] == "metric_unavailable"

    unfocused = _calibrated(clock)
    _feed(unfocused, clock, eeg_alpha=0.0, eeg_theta=0.4)
    assert _targets(unfocused) == [("focus_low_smr", "primary_frequency", 14.0)]
    clock.now += 31.0
    _feed(unfocused, clock, eeg_alpha=0.0, eeg_theta=0.4)
    decision = unfocused.get_adaptation_history()[0]
    assert (decision["verification_result"], decision["effectiveness_score"]) == (
        "partially_effective",
        0.5,
    )


def test_loop_lifecycle_rules_metrics_and_history(clock: _Clock) -> None:
    """A running loop cannot start again, an idle one ignores samples, and reports read back."""
    loop = ClosedLoopCompatibilityOrchestrator()
    assert loop.ingest_biometric(BiometricSample(timestamp=clock.now, heart_rate=60.0)) is None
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


def test_external_parameters_start_the_loop_clamp_and_skip(clock: _Clock) -> None:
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
    assert loop.start_time == clock.now
    assert [(item["parameter"], item["target_value"]) for item in applied] == [("amplitude", 1.0)]


@pytest.mark.parametrize("samples_before", [0, 10])
def test_an_external_update_during_calibration_keeps_calibrating(
    clock: _Clock, samples_before: int
) -> None:
    """An update to an idle or calibrating loop leaves calibration to finish its baseline."""
    loop = ClosedLoopCompatibilityOrchestrator()
    if samples_before:
        loop.start()
        for _ in range(samples_before):
            _feed(loop, clock)
    loop.apply_external_parameters(
        {"primary_frequency": 8.0},
        source="arsis_bridge_auto",
        trigger_metric="stress_level",
        trigger_value=0.8,
        trigger_threshold=0.7,
        confidence_score=0.9,
        expected_effect="calmer",
    )
    assert loop.status_payload()["state"] == "calibrating"
    for _ in range(30 - samples_before):
        _feed(loop, clock)
    assert loop.status_payload()["state"] == "running"
    assert loop.baseline_signature is not None
    assert loop.baseline_signature.stress_level == pytest.approx(1.0 - 35.0 / 60.0)


@pytest.mark.parametrize(
    ("score", "level"),
    [(0.9, "high"), (0.6, "medium"), (0.3, "low"), (0.0, "uncertain")],
)
def test_confidence_scores_map_to_levels(clock: _Clock, score: float, level: str) -> None:
    """Scores above 0.8, 0.5 and 0 read high, medium and low; zero reads uncertain."""
    loop = ClosedLoopCompatibilityOrchestrator()
    (applied,) = loop.apply_external_parameters(
        {"primary_frequency": 8.0},
        source="external",
        trigger_metric="stress_level",
        trigger_value=0.9,
        trigger_threshold=0.7,
        confidence_score=score,
        expected_effect="calmer",
    )
    assert applied["confidence"] == level


def test_other_parameters_pass_unclamped_and_verification_can_be_off(clock: _Clock) -> None:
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

    # Rate-of-change and unknown rule conditions.
    rate_rule = AdaptationRule(
        "rate_stress", "Stress spike", "stress_level", "change_rate", 0.2, "pan", 0.1
    )
    sig_t0 = ConsciousnessSignature(timestamp=clock.now, stress_level=0.2)
    sig_t1_slow = ConsciousnessSignature(timestamp=clock.now + 10.0, stress_level=0.3)
    sig_t1_fast = ConsciousnessSignature(timestamp=clock.now + 1.0, stress_level=0.7)
    assert rate_rule.evaluate(sig_t0, None) == (False, 0.0)
    assert rate_rule.evaluate(sig_t0, sig_t0) == (False, 0.0)
    assert rate_rule.evaluate(sig_t1_slow, sig_t0) == (False, 0.0)
    triggered, conf = rate_rule.evaluate(sig_t1_fast, sig_t0)
    assert triggered is True and conf > 0.0

    missing_prev_rule = AdaptationRule(
        "rate_custom", "Custom", "custom_metric", "change_rate", 0.1, "pan", 0.1
    )
    sig_with_custom = ConsciousnessSignature(
        timestamp=clock.now + 2.0, components={"custom_metric": 0.9}
    )
    assert missing_prev_rule.evaluate(sig_with_custom, sig_t0) == (False, 0.0)

    unknown_cond = AdaptationRule(
        "unknown_cond", "Unknown", "stress_level", "unknown_op", 0.1, "pan", 0.1
    )
    assert unknown_cond.evaluate(sig_t1_fast, sig_t0) == (False, 0.0)

    # Relative adjustment on a non-frequency/non-amplitude parameter and amplitude clamping.
    rel_loop = _calibrated(clock)
    rel_loop.parameters.pan = 0.4
    rel_loop.rules = [
        AdaptationRule(
            "rel_pan",
            "Pan shift",
            "stress_level",
            "above",
            0.5,
            "pan",
            0.5,
            adjustment_type="relative",
            cooldown_sec=1.0,
        )
    ]
    _feed(rel_loop, clock, hrv_rmssd=5.0)
    assert rel_loop.parameters.pan == pytest.approx(0.6)

    clock.now += 12.0
    rel_loop.rules = [
        AdaptationRule(
            "amp_boost",
            "Amp boost",
            "stress_level",
            "above",
            0.5,
            "amplitude",
            0.5,
            cooldown_sec=1.0,
        )
    ]
    _feed(rel_loop, clock, hrv_rmssd=5.0)
    assert rel_loop.parameters.amplitude == 1.0

    # Erasure drops the account's live orchestrator and stops it without affecting others.
    erased_loop = create_closedloop_compat_orchestrator(owner="erase-user")
    erased_loop.start()
    with Session(create_engine("sqlite:///:memory:")) as db:
        assert forget_closed_loop("erase-user", db) == 1
        assert erased_loop.state is LoopState.IDLE
        assert forget_closed_loop("erase-user", db) == 0
