# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Closed-Loop Compatibility
"""Standalone-compatible closed-loop orchestrator."""

from __future__ import annotations

import time
from collections import deque
from dataclasses import asdict, dataclass, field
from enum import StrEnum
from typing import TYPE_CHECKING, Any

from fluctara.closedloop.state_metrics import (
    arousal_from_heart_rate,
    focus_from_bands,
    stress_from_rmssd,
)

if TYPE_CHECKING:
    from sqlalchemy.orm import Session


class LoopState(StrEnum):
    """Lifecycle states of the compatibility closed-loop orchestrator."""

    IDLE = "idle"
    INITIALIZING = "initializing"
    CALIBRATING = "calibrating"
    RUNNING = "running"
    ADAPTING = "adapting"
    PAUSED = "paused"
    ERROR = "error"


class AdaptationConfidence(StrEnum):
    """Discrete confidence bands assigned to adaptation decisions."""

    HIGH = "high"
    MEDIUM = "medium"
    LOW = "low"
    UNCERTAIN = "uncertain"


@dataclass
class BiometricSample:
    """Single multimodal biometric reading ingested by the compatibility loop."""

    timestamp: float
    heart_rate: float | None = None
    hrv_rmssd: float | None = None
    hrv_sdnn: float | None = None
    coherence: float | None = None
    respiratory_rate: float | None = None
    eeg_alpha: float | None = None
    eeg_theta: float | None = None
    eeg_gamma: float | None = None
    eeg_beta: float | None = None
    eda: float | None = None
    temperature: float | None = None
    blood_glucose: float | None = None
    source_device: str = "api"
    quality_score: float = 1.0


@dataclass
class ConsciousnessSignature:
    """Derived physiological and EEG summary over recent biometric samples."""

    timestamp: float
    coherence_index: float = 0.0
    arousal_level: float = 0.5
    valence: float = 0.5
    focus_index: float = 0.5
    relaxation_index: float = 0.5
    flow_probability: float = 0.0
    stress_level: float = 0.5
    recovery_state: float = 0.5
    data_quality: float = 1.0
    source_count: int = 0
    components: dict[str, float] = field(default_factory=dict)


@dataclass
class AdaptationDecision:
    """Recorded parameter adjustment and its post-window verification outcome."""

    timestamp: float
    decision_id: str
    parameter: str
    current_value: float
    target_value: float
    change_amount: float
    trigger_metric: str
    trigger_value: float
    trigger_threshold: float
    rule_id: str
    confidence: AdaptationConfidence
    confidence_score: float
    expected_effect: str
    expected_magnitude: float
    verification_metric: str
    #: Sign the verification metric should move by for the adaptation to count as
    #: effective (+1 increase, -1 decrease). Carried from the triggering rule.
    expected_direction: int = 1
    verification_window_sec: float = 30.0
    applied: bool = False
    verified: bool = False
    verification_result: str | None = None
    effectiveness_score: float | None = None


@dataclass
class EntrainmentParameters:
    """Active audio-entrainment frequency, amplitude, and SCPN layer settings."""

    primary_frequency: float = 10.0
    secondary_frequency: float | None = None
    tertiary_frequency: float | None = None
    carrier_frequency: float = 200.0
    carrier_2_frequency: float | None = None
    carrier_3_frequency: float | None = None
    amplitude: float = 0.7
    pan: float = 0.0
    modulation_depth: float = 1.0
    modulation_type: str = "binaural"
    scpn_layer: int = 3
    layer_intensity: float = 1.0


@dataclass
class LoopMetrics:
    """Cumulative sample, adaptation, confidence, and effectiveness counters."""

    total_samples: int = 0
    total_adaptations: int = 0
    successful_adaptations: int = 0
    failed_adaptations: int = 0
    avg_response_time_ms: float = 0.0
    avg_adaptation_confidence: float = 0.0
    avg_effectiveness: float = 0.0
    current_state: str = "idle"
    uptime_seconds: float = 0.0
    last_adaptation_time: float | None = None


class AdaptationRule:
    """Threshold or rate-of-change rule mapping a signature metric to an adjustment."""

    def __init__(
        self,
        rule_id: str,
        name: str,
        trigger_metric: str,
        condition: str,
        threshold: float,
        parameter: str,
        adjustment: float,
        adjustment_type: str = "absolute",
        cooldown_sec: float = 30.0,
        expected_effect: str = "",
        verification_metric: str | None = None,
        expected_direction: int = 1,
    ) -> None:
        """Configure rule trigger criteria, parameter target, cooldown, and verification."""
        self.rule_id = rule_id
        self.name = name
        self.trigger_metric = trigger_metric
        self.condition = condition
        self.threshold = threshold
        self.parameter = parameter
        self.adjustment = adjustment
        self.adjustment_type = adjustment_type
        self.base_cooldown_sec = cooldown_sec
        self.cooldown_sec = cooldown_sec
        self.expected_effect = expected_effect
        self.verification_metric = verification_metric or trigger_metric
        # Which way the verification metric should move for this rule to count as
        # effective: +1 = increase, -1 = decrease. It is NOT derivable from the
        # parameter change or the trigger condition — a boost rule raises its metric
        # while a "reduce" rule lowers it, and "deepen relaxation" raises a metric it
        # triggered on being *above* threshold — so each rule states it explicitly.
        self.expected_direction = 1 if expected_direction >= 0 else -1
        self.last_triggered = 0.0

    def evaluate(
        self,
        signature: ConsciousnessSignature,
        prev_signature: ConsciousnessSignature | None,
    ) -> tuple[bool, float]:
        """Evaluate this rule against ``signature`` and return ``(triggered, confidence)``."""
        current_time = time.time()
        if current_time - self.last_triggered < self.cooldown_sec:
            return False, 0.0

        metric_value = getattr(
            signature,
            self.trigger_metric,
            signature.components.get(self.trigger_metric),
        )
        if metric_value is None:
            return False, 0.0

        triggered = False
        confidence = 0.0
        if self.condition == "above":
            if metric_value > self.threshold:
                triggered = True
                confidence = min(
                    1.0,
                    (metric_value - self.threshold) / (self.threshold * 0.5 + 0.1),
                )
        elif self.condition == "below":
            if metric_value < self.threshold:
                triggered = True
                confidence = min(
                    1.0,
                    (self.threshold - metric_value) / (self.threshold * 0.5 + 0.1),
                )
        elif self.condition == "change_rate" and prev_signature is not None:
            prev_value = getattr(
                prev_signature,
                self.trigger_metric,
                prev_signature.components.get(self.trigger_metric),
            )
            if prev_value is not None:
                time_diff = signature.timestamp - prev_signature.timestamp
                if time_diff > 0:
                    rate = abs(metric_value - prev_value) / time_diff
                    if rate > self.threshold:
                        triggered = True
                        confidence = min(1.0, rate / self.threshold)

        confidence *= signature.data_quality
        if triggered:
            self.last_triggered = current_time
        return triggered, confidence

    def to_dict(self) -> dict[str, Any]:
        """Return a JSON-serialisable summary of this rule's configuration."""
        return {
            "rule_id": self.rule_id,
            "name": self.name,
            "trigger_metric": self.trigger_metric,
            "condition": self.condition,
            "threshold": self.threshold,
            "parameter": self.parameter,
            "adjustment": self.adjustment,
            "cooldown_sec": self.cooldown_sec,
            "expected_effect": self.expected_effect,
        }


def _serialize_decision(decision: AdaptationDecision) -> dict[str, Any]:
    payload = asdict(decision)
    payload["confidence"] = decision.confidence.value
    return payload


class ClosedLoopCompatibilityOrchestrator:
    """Stateful rule-driven closed-loop orchestrator for compatibility routes."""

    DEFAULT_RULES: tuple[AdaptationRule, ...] = (
        AdaptationRule(
            rule_id="stress_high_reduce_freq",
            name="High Stress -> Lower Frequency",
            trigger_metric="stress_level",
            condition="above",
            threshold=0.7,
            parameter="primary_frequency",
            adjustment=-2.0,
            cooldown_sec=45.0,
            expected_effect="Activate parasympathetic via theta/alpha shift",
            expected_direction=-1,  # stress_level should fall
        ),
        AdaptationRule(
            rule_id="coherence_low_boost",
            name="Low Coherence -> Schumann Resonance",
            trigger_metric="coherence_index",
            condition="below",
            threshold=0.4,
            parameter="primary_frequency",
            adjustment=7.83,
            adjustment_type="set",
            cooldown_sec=60.0,
            expected_effect="Ground to Earth frequency for coherence",
        ),
        AdaptationRule(
            rule_id="focus_low_smr",
            name="Low Focus -> SMR Enhancement",
            trigger_metric="focus_index",
            condition="below",
            threshold=0.4,
            parameter="primary_frequency",
            adjustment=14.0,
            adjustment_type="set",
            cooldown_sec=45.0,
            expected_effect="Enhance sensorimotor rhythm for focus",
        ),
        AdaptationRule(
            rule_id="arousal_high_calm",
            name="High Arousal -> Alpha Calming",
            trigger_metric="arousal_level",
            condition="above",
            threshold=0.8,
            parameter="primary_frequency",
            adjustment=10.0,
            adjustment_type="set",
            cooldown_sec=30.0,
            expected_effect="Reduce arousal via alpha entrainment",
            expected_direction=-1,  # arousal_level should fall
        ),
        AdaptationRule(
            rule_id="arousal_low_activate",
            name="Low Arousal -> Beta Activation",
            trigger_metric="arousal_level",
            condition="below",
            threshold=0.2,
            parameter="primary_frequency",
            adjustment=18.0,
            adjustment_type="set",
            cooldown_sec=30.0,
            expected_effect="Increase alertness via beta entrainment",
        ),
        AdaptationRule(
            rule_id="hrv_low_coherence",
            name="Low HRV -> Coherence Protocol",
            trigger_metric="hrv_rmssd",
            condition="below",
            threshold=25.0,
            parameter="primary_frequency",
            adjustment=0.1,
            adjustment_type="set",
            cooldown_sec=120.0,
            expected_effect="Activate HRV coherence through breath pacing",
        ),
        AdaptationRule(
            rule_id="relaxation_deepen",
            name="Good Relaxation -> Deepen with Theta",
            trigger_metric="relaxation_index",
            condition="above",
            threshold=0.7,
            parameter="primary_frequency",
            adjustment=-1.5,
            cooldown_sec=60.0,
            expected_effect="Deepen relaxation state progressively",
        ),
        AdaptationRule(
            rule_id="flow_maintain",
            name="Flow Detected -> Optimize Gamma",
            trigger_metric="flow_probability",
            condition="above",
            threshold=0.6,
            parameter="secondary_frequency",
            adjustment=40.0,
            adjustment_type="set",
            cooldown_sec=90.0,
            expected_effect="Maintain flow with gamma overlay",
        ),
        AdaptationRule(
            rule_id="alpha_boost_needed",
            name="Low Alpha -> Boost Alpha Entrainment",
            trigger_metric="eeg_alpha",
            condition="below",
            threshold=0.3,
            parameter="primary_frequency",
            adjustment=10.5,
            adjustment_type="set",
            cooldown_sec=45.0,
            expected_effect="Boost alpha production",
        ),
        AdaptationRule(
            rule_id="no_response_boost",
            name="No Response -> Increase Amplitude",
            trigger_metric="avg_effectiveness",
            condition="below",
            threshold=0.3,
            parameter="amplitude",
            adjustment=0.1,
            cooldown_sec=120.0,
            expected_effect="Increase stimulus intensity",
        ),
    )

    def __init__(
        self,
        aggressiveness: float = 0.5,
        verification_enabled: bool = True,
        max_adaptations_per_minute: int = 4,
    ) -> None:
        """Initialise an idle orchestrator with bounded aggressiveness and cloned rules."""
        self.aggressiveness = max(0.1, min(1.0, aggressiveness))
        self.verification_enabled = verification_enabled
        self.max_adaptations_per_minute = max_adaptations_per_minute
        self.state = LoopState.IDLE
        self.start_time: float | None = None
        self.parameters = EntrainmentParameters()
        self.biometric_buffer: deque[BiometricSample] = deque(maxlen=300)
        self.signature_history: deque[ConsciousnessSignature] = deque(maxlen=120)
        self.adaptation_history: deque[AdaptationDecision] = deque(maxlen=100)
        self.pending_verifications: list[AdaptationDecision] = []
        self.rules = [self._clone_rule(rule) for rule in self.DEFAULT_RULES]
        self.metrics = LoopMetrics()
        self.adaptations_this_minute: list[float] = []
        self.baseline_signature: ConsciousnessSignature | None = None
        self.calibration_samples: list[BiometricSample] = []
        self._apply_cooldowns()

    def start(self, initial_parameters: EntrainmentParameters | None = None) -> bool:
        """Reset buffers and enter calibration, returning ``False`` if already active."""
        if self.state in {LoopState.CALIBRATING, LoopState.RUNNING, LoopState.ADAPTING}:
            return False
        self.state = LoopState.INITIALIZING
        self.start_time = time.time()
        self.biometric_buffer.clear()
        self.signature_history.clear()
        self.adaptation_history.clear()
        self.pending_verifications.clear()
        self.calibration_samples.clear()
        self.adaptations_this_minute.clear()
        self.baseline_signature = None
        self.metrics = LoopMetrics()
        if initial_parameters is not None:
            self.parameters = initial_parameters
        self.state = LoopState.CALIBRATING
        return True

    def stop(self) -> None:
        """Stop the closed loop and return its state to idle."""
        self.state = LoopState.IDLE

    def set_aggressiveness(self, value: float) -> None:
        """Clamp aggressiveness to ``[0.1, 1.0]`` and rescale rule cooldowns."""
        self.aggressiveness = max(0.1, min(1.0, value))
        self._apply_cooldowns()

    def ingest_biometric(
        self,
        sample: BiometricSample,
    ) -> ConsciousnessSignature | None:
        """Ingest one biometric sample, updating calibration, adaptations, and verification."""
        if self.state is LoopState.IDLE:
            return None

        self.biometric_buffer.append(sample)
        self.metrics.total_samples += 1

        if self.state is LoopState.CALIBRATING:
            self.calibration_samples.append(sample)
            if len(self.calibration_samples) >= 30:
                self.baseline_signature = self._calculate_baseline()
                self.state = LoopState.RUNNING

        signature = self._compute_signature()
        self.signature_history.append(signature)

        if self.state is LoopState.RUNNING:
            self._check_adaptations(signature)
            self._verify_pending_adaptations(signature)

        return signature

    def get_current_parameters(self) -> dict[str, Any]:
        """Return the current entrainment parameters as a dictionary."""
        return asdict(self.parameters)

    def get_current_signature(self) -> dict[str, Any] | None:
        """Return the latest computed consciousness signature, or ``None`` if empty."""
        if not self.signature_history:
            return None
        return asdict(self.signature_history[-1])

    def get_metrics(self) -> dict[str, Any]:
        """Return current loop metrics with refreshed state, uptime, and confidence."""
        self.metrics.current_state = self.state.value
        if self.start_time is not None and self.state is not LoopState.IDLE:
            self.metrics.uptime_seconds = time.time() - self.start_time
        if self.adaptation_history:
            confidences = [item.confidence_score for item in self.adaptation_history]
            self.metrics.avg_adaptation_confidence = sum(confidences) / len(confidences)
        return asdict(self.metrics)

    def get_adaptation_history(self, limit: int = 20) -> list[dict[str, Any]]:
        """Return up to ``limit`` most recent serialised adaptation decisions."""
        history = list(self.adaptation_history)[-limit:]
        return [_serialize_decision(item) for item in history]

    def get_signature_history(self, limit: int = 60) -> list[dict[str, Any]]:
        """Return up to ``limit`` most recent serialised consciousness signatures."""
        history = list(self.signature_history)[-limit:]
        return [asdict(item) for item in history]

    def get_rules(self) -> list[dict[str, Any]]:
        """Return all active adaptation rules as dictionaries."""
        return [rule.to_dict() for rule in self.rules]

    def status_payload(self) -> dict[str, Any]:
        """Return the composite loop status, signature, parameters, and metrics payload."""
        return {
            "state": self.state.value,
            "signature": self.get_current_signature(),
            "parameters": self.get_current_parameters(),
            "metrics": self.get_metrics(),
        }

    def apply_external_parameters(
        self,
        updates: dict[str, float | None],
        *,
        source: str,
        trigger_metric: str,
        trigger_value: float,
        trigger_threshold: float,
        confidence_score: float,
        expected_effect: str,
        verification_metric: str | None = None,
    ) -> list[dict[str, Any]]:
        """Apply clamped parameter updates from an external bridge, starting the loop if idle."""
        if self.state is LoopState.IDLE:
            self.start()

        applied: list[dict[str, Any]] = []
        for parameter, target_value in updates.items():
            if target_value is None or not hasattr(self.parameters, parameter):
                continue

            current_value = getattr(self.parameters, parameter, 0.0)
            current_numeric = float(current_value or 0.0)
            target_numeric = float(target_value)

            if parameter == "amplitude":
                target_numeric = max(0.1, min(1.0, target_numeric))
            elif parameter in {
                "primary_frequency",
                "secondary_frequency",
                "tertiary_frequency",
            }:
                target_numeric = max(0.1, min(100.0, target_numeric))

            if abs(target_numeric - current_numeric) < 1e-9:
                continue

            now = time.time()
            change_amount = target_numeric - current_numeric
            # External callers give no explicit direction; infer that the metric
            # should move back toward its threshold — down if it breached above,
            # up otherwise.
            external_direction = -1 if trigger_value > trigger_threshold else 1
            decision = AdaptationDecision(
                timestamp=now,
                decision_id=f"{source}_{parameter}_{int(now * 1000)}",
                parameter=parameter,
                current_value=current_numeric,
                target_value=target_numeric,
                change_amount=change_amount,
                trigger_metric=trigger_metric,
                trigger_value=trigger_value,
                trigger_threshold=trigger_threshold,
                rule_id=source,
                confidence=self._confidence_level(confidence_score),
                confidence_score=confidence_score,
                expected_effect=expected_effect,
                expected_magnitude=abs(change_amount) / max(abs(current_numeric), 1.0),
                verification_metric=verification_metric or trigger_metric,
                expected_direction=external_direction,
            )
            self._apply_adaptation(decision)
            applied.append(_serialize_decision(decision))

        return applied

    def _apply_cooldowns(self) -> None:
        cooldown_multiplier = 2.0 - self.aggressiveness
        for rule in self.rules:
            rule.cooldown_sec = rule.base_cooldown_sec * cooldown_multiplier

    def _calculate_baseline(self) -> ConsciousnessSignature:
        baseline = ConsciousnessSignature(timestamp=time.time())
        hrv_values = [sample.hrv_rmssd for sample in self.calibration_samples if sample.hrv_rmssd]
        if hrv_values:
            average_hrv = sum(hrv_values) / len(hrv_values)
            baseline.relaxation_index = min(1.0, average_hrv / 60.0)
            baseline.stress_level = 1.0 - baseline.relaxation_index
        return baseline

    def _compute_signature(self) -> ConsciousnessSignature:
        current_time = time.time()
        recent_samples = [
            sample for sample in self.biometric_buffer if current_time - sample.timestamp < 10.0
        ]
        if not recent_samples:
            return ConsciousnessSignature(timestamp=current_time)

        signature = ConsciousnessSignature(
            timestamp=current_time,
            source_count=len({sample.source_device for sample in recent_samples}),
        )
        hr_values = [
            sample.heart_rate for sample in recent_samples if sample.heart_rate is not None
        ]
        if hr_values:
            average_hr = sum(hr_values) / len(hr_values)
            signature.components["heart_rate"] = average_hr
            signature.arousal_level = arousal_from_heart_rate(average_hr)

        hrv_values = [sample.hrv_rmssd for sample in recent_samples if sample.hrv_rmssd is not None]
        if hrv_values:
            average_hrv = sum(hrv_values) / len(hrv_values)
            signature.components["hrv_rmssd"] = average_hrv
            signature.relaxation_index = min(1.0, average_hrv / 60.0)
            signature.stress_level = stress_from_rmssd(average_hrv)

        coherence_values = [
            sample.coherence for sample in recent_samples if sample.coherence is not None
        ]
        if coherence_values:
            signature.coherence_index = sum(coherence_values) / len(coherence_values)
            signature.components["coherence"] = signature.coherence_index

        alpha_values = [
            sample.eeg_alpha for sample in recent_samples if sample.eeg_alpha is not None
        ]
        theta_values = [
            sample.eeg_theta for sample in recent_samples if sample.eeg_theta is not None
        ]
        beta_values = [sample.eeg_beta for sample in recent_samples if sample.eeg_beta is not None]
        gamma_values = [
            sample.eeg_gamma for sample in recent_samples if sample.eeg_gamma is not None
        ]
        if alpha_values:
            signature.components["eeg_alpha"] = sum(alpha_values) / len(alpha_values)
        if theta_values:
            signature.components["eeg_theta"] = sum(theta_values) / len(theta_values)
        if beta_values:
            signature.components["eeg_beta"] = sum(beta_values) / len(beta_values)
        if gamma_values:
            signature.components["eeg_gamma"] = sum(gamma_values) / len(gamma_values)
        if alpha_values and theta_values:
            alpha = signature.components["eeg_alpha"]
            theta = signature.components["eeg_theta"]
            signature.focus_index = focus_from_bands(alpha, theta)
        if signature.focus_index > 0.6 and 0.4 < signature.arousal_level < 0.7:
            if gamma_values and signature.components.get("eeg_gamma", 0.0) > 0.3:
                signature.flow_probability = 0.7 + (signature.focus_index - 0.6) * 0.5
            else:
                signature.flow_probability = 0.4 + signature.focus_index * 0.3

        quality_scores = [sample.quality_score for sample in recent_samples]
        signature.data_quality = sum(quality_scores) / len(quality_scores)

        if self.baseline_signature is not None and self.baseline_signature.stress_level > 0:
            baseline_stress = self.baseline_signature.stress_level
            signature.recovery_state = max(
                0.0,
                min(1.0, 1.0 - signature.stress_level / baseline_stress),
            )

        return signature

    def _check_adaptations(self, signature: ConsciousnessSignature) -> None:
        current_time = time.time()
        self.adaptations_this_minute = [
            item for item in self.adaptations_this_minute if current_time - item < 60.0
        ]
        if len(self.adaptations_this_minute) >= self.max_adaptations_per_minute:
            return

        prev_signature = self.signature_history[-2] if len(self.signature_history) >= 2 else None
        triggered_rules: list[tuple[AdaptationRule, float]] = []
        for rule in self.rules:
            triggered, confidence = rule.evaluate(signature, prev_signature)
            if triggered:
                triggered_rules.append((rule, confidence))
        if not triggered_rules:
            return

        triggered_rules.sort(key=lambda item: item[1], reverse=True)
        rule, confidence = triggered_rules[0]
        confidence_threshold = 0.5 * (1.0 - self.aggressiveness * 0.5)
        if confidence < confidence_threshold:
            return

        current_value = getattr(self.parameters, rule.parameter, None)
        current_numeric = float(current_value or 0.0)
        if rule.adjustment_type == "set":
            target_value = rule.adjustment
            change_amount = target_value - current_numeric
        elif rule.adjustment_type == "relative":
            change_amount = current_numeric * rule.adjustment
            target_value = current_numeric + change_amount
        else:
            change_amount = rule.adjustment
            target_value = current_numeric + change_amount

        if rule.parameter == "amplitude":
            target_value = max(0.1, min(1.0, target_value))
        elif rule.parameter in {
            "primary_frequency",
            "secondary_frequency",
            "tertiary_frequency",
        }:
            target_value = max(0.1, min(100.0, target_value))

        decision = AdaptationDecision(
            timestamp=current_time,
            decision_id=f"adapt_{int(current_time * 1000)}",
            parameter=rule.parameter,
            current_value=current_numeric,
            target_value=target_value,
            change_amount=change_amount,
            trigger_metric=rule.trigger_metric,
            trigger_value=float(
                getattr(
                    signature,
                    rule.trigger_metric,
                    signature.components.get(rule.trigger_metric, 0.0),
                )
                or 0.0
            ),
            trigger_threshold=rule.threshold,
            rule_id=rule.rule_id,
            confidence=self._confidence_level(confidence),
            confidence_score=confidence,
            expected_effect=rule.expected_effect,
            expected_magnitude=abs(change_amount) / max(abs(current_numeric), 1.0),
            verification_metric=rule.verification_metric,
            expected_direction=rule.expected_direction,
        )
        self._apply_adaptation(decision)

    def _apply_adaptation(self, decision: AdaptationDecision) -> None:
        previous_state = self.state
        self.state = LoopState.ADAPTING
        setattr(self.parameters, decision.parameter, decision.target_value)
        decision.applied = True
        if self.verification_enabled:
            self.pending_verifications.append(decision)
        self.adaptation_history.append(decision)
        self.adaptations_this_minute.append(decision.timestamp)
        self.metrics.total_adaptations += 1
        self.metrics.last_adaptation_time = decision.timestamp
        # Return to the state the adaptation interrupted: an external update during
        # calibration must not end calibration, or the loop would run with no baseline.
        self.state = previous_state

    def _verify_pending_adaptations(self, signature: ConsciousnessSignature) -> None:
        current_time = time.time()
        for decision in self.pending_verifications[:]:
            if current_time - decision.timestamp < decision.verification_window_sec:
                continue
            metric_value = getattr(
                signature,
                decision.verification_metric,
                signature.components.get(decision.verification_metric),
            )
            if metric_value is None:
                decision.verified = True
                decision.verification_result = "metric_unavailable"
                self.pending_verifications.remove(decision)
                continue

            baseline_value = decision.trigger_value
            expected_direction = decision.expected_direction
            actual_change = float(metric_value) - baseline_value
            expected_change = expected_direction * abs(decision.expected_magnitude) * baseline_value
            if abs(expected_change) > 0.01:
                effectiveness = min(1.0, actual_change / expected_change)
            else:
                effectiveness = 0.5
            decision.verified = True
            decision.effectiveness_score = max(0.0, effectiveness)

            if effectiveness > 0.5:
                decision.verification_result = "effective"
                self.metrics.successful_adaptations += 1
            elif effectiveness > 0.2:
                decision.verification_result = "partially_effective"
            else:
                decision.verification_result = "ineffective"
                self.metrics.failed_adaptations += 1

            total_verified = self.metrics.successful_adaptations + self.metrics.failed_adaptations
            if total_verified > 0:
                self.metrics.avg_effectiveness = (
                    self.metrics.avg_effectiveness * (total_verified - 1) + effectiveness
                ) / total_verified
            self.pending_verifications.remove(decision)

    def _clone_rule(self, rule: AdaptationRule) -> AdaptationRule:
        return AdaptationRule(
            rule_id=rule.rule_id,
            name=rule.name,
            trigger_metric=rule.trigger_metric,
            condition=rule.condition,
            threshold=rule.threshold,
            parameter=rule.parameter,
            adjustment=rule.adjustment,
            adjustment_type=rule.adjustment_type,
            cooldown_sec=rule.base_cooldown_sec,
            expected_effect=rule.expected_effect,
            verification_metric=rule.verification_metric,
            expected_direction=rule.expected_direction,
        )

    @staticmethod
    def _confidence_level(score: float) -> AdaptationConfidence:
        if score > 0.8:
            return AdaptationConfidence.HIGH
        if score > 0.5:
            return AdaptationConfidence.MEDIUM
        if score > 0.0:
            return AdaptationConfidence.LOW
        return AdaptationConfidence.UNCERTAIN


# Per-owner orchestrators, keyed by the authenticated token subject. A closed
# loop holds a user's biometric signature history (derived from ingested
# HR/HRV/EEG/glucose) and live entrainment parameters, so it must never be
# reachable through another user's token. owner=None keeps a single shared
# instance for direct/unit callers, byte-unchanged.
_orchestrators: dict[str | None, ClosedLoopCompatibilityOrchestrator] = {}


def get_closedloop_compat_orchestrator(
    owner: str | None = None,
) -> ClosedLoopCompatibilityOrchestrator:
    """Return ``owner``'s compatibility orchestrator, creating a default one if absent."""
    orchestrator = _orchestrators.get(owner)
    if orchestrator is None:
        orchestrator = ClosedLoopCompatibilityOrchestrator()
        _orchestrators[owner] = orchestrator
    return orchestrator


def create_closedloop_compat_orchestrator(
    aggressiveness: float = 0.5,
    verification_enabled: bool = True,
    max_adaptations_per_minute: int = 4,
    owner: str | None = None,
) -> ClosedLoopCompatibilityOrchestrator:
    """Create and register a configured compatibility orchestrator for ``owner``."""
    orchestrator = ClosedLoopCompatibilityOrchestrator(
        aggressiveness=aggressiveness,
        verification_enabled=verification_enabled,
        max_adaptations_per_minute=max_adaptations_per_minute,
    )
    _orchestrators[owner] = orchestrator
    return orchestrator


def forget_closed_loop(user_id: str, db: Session) -> int:
    """Drop ``user_id``'s closed loop with its baseline, signatures and adaptations.

    Returns 1 when the account had a loop and 0 otherwise. The loop lives in process memory,
    so ``db`` is not needed, and no loop is created just to forget it.
    """
    del db
    orchestrator = _orchestrators.pop(user_id, None)
    if orchestrator is None:
        return 0
    orchestrator.stop()
    return 1
