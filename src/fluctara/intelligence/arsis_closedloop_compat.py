# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — ARSIS Closed-Loop Compatibility
"""Standalone-compatible bridge from ARSIS recommendations into closed-loop adaptation."""

from __future__ import annotations

from dataclasses import asdict, dataclass, field
from datetime import UTC, datetime, timedelta
from enum import StrEnum
from threading import Event, RLock, Thread
from typing import Any

from fluctara.closedloop.compat import (
    ClosedLoopCompatibilityOrchestrator,
    LoopState,
    get_closedloop_compat_orchestrator,
)
from fluctara.intelligence.arsis import ARSISService, get_arsis_service


class IntegrationMode(StrEnum):
    MANUAL = "manual"
    SEMI_AUTO = "semi_auto"
    FULL_AUTO = "full_auto"


@dataclass(slots=True)
class IntegrationConfig:
    mode: IntegrationMode = IntegrationMode.SEMI_AUTO
    min_confidence_threshold: float = 0.75
    max_adaptations_per_hour: int = 6
    cooldown_seconds: int = 300
    require_biometric_trigger: bool = True
    notify_on_auto_apply: bool = True
    stress_threshold: float = 70.0
    coherence_threshold: float = 0.3
    hrv_low_threshold: float = 20.0
    max_frequency_change: float = 5.0
    min_frequency: float = 0.5
    max_frequency: float = 50.0
    monitor_interval_seconds: float = 0.1


@dataclass(slots=True)
class AdaptationResult:
    success: bool
    recommendation_id: str
    applied_at: datetime
    parameters_before: dict[str, Any]
    parameters_after: dict[str, Any]
    applied_updates: dict[str, float]
    applied_decisions: list[dict[str, Any]]
    trigger_reason: str
    confidence: float
    automatic: bool
    error_message: str | None = None

    def to_dict(self) -> dict[str, Any]:
        payload = asdict(self)
        payload["applied_at"] = self.applied_at.isoformat()
        return payload


@dataclass(slots=True)
class IntegrationState:
    enabled: bool = False
    mode: IntegrationMode = IntegrationMode.MANUAL
    last_adaptation_time: datetime | None = None
    adaptations_this_hour: int = 0
    hour_start: datetime | None = None
    pending_recommendation: dict[str, Any] | None = None
    current_session_id: str | None = None
    effectiveness_scores: list[float] = field(default_factory=list)
    last_result: AdaptationResult | None = None
    recent_results: list[AdaptationResult] = field(default_factory=list)


class ARSISClosedLoopBridge:
    def __init__(
        self,
        config: IntegrationConfig | None = None,
        owner: str | None = None,
    ) -> None:
        self.config = config or IntegrationConfig()
        # The token subject this bridge automates for. It sits on the same-owner
        # closed loop, so one user's automation never reads or drives another
        # user's biometric loop. owner=None keeps the legacy shared bridge.
        self._owner = owner
        self.state = IntegrationState(mode=self.config.mode)
        self._arsis_service: ARSISService | None = None
        self._closedloop: ClosedLoopCompatibilityOrchestrator | None = None
        self._monitor_thread: Thread | None = None
        self._stop_event = Event()
        self._lock = RLock()

    def initialize(
        self,
        arsis_service: ARSISService | None = None,
        closedloop_service: ClosedLoopCompatibilityOrchestrator | None = None,
    ) -> None:
        with self._lock:
            self._arsis_service = arsis_service or get_arsis_service()
            self._closedloop = closedloop_service or get_closedloop_compat_orchestrator(self._owner)

    def start(self, session_id: str | None = None) -> dict[str, Any]:
        with self._lock:
            self.initialize()
            now = datetime.now(UTC)
            self.state.enabled = True
            self.state.mode = self.config.mode
            self.state.current_session_id = session_id or (
                f"arsis_closedloop_{now.strftime('%Y%m%d_%H%M%S')}"
            )
            self.state.hour_start = now
            self.state.adaptations_this_hour = 0
            self.state.last_adaptation_time = None
            self.state.pending_recommendation = None
            self.state.last_result = None

            if self._closedloop is not None and self._closedloop.state is LoopState.IDLE:
                self._closedloop.start()

            self._ensure_monitor_thread()
            return {
                "status": "started",
                "session_id": self.state.current_session_id,
                "mode": self.state.mode.value,
            }

    def stop(self) -> dict[str, Any]:
        with self._lock:
            self.state.enabled = False
        self._stop_event.set()
        if self._monitor_thread is not None and self._monitor_thread.is_alive():
            self._monitor_thread.join(timeout=1.0)
        self._monitor_thread = None
        return {
            "status": "stopped",
            "session_id": self.state.current_session_id,
            "total_adaptations": self.state.adaptations_this_hour,
        }

    def set_mode(self, mode: str) -> IntegrationMode:
        with self._lock:
            try:
                self.config.mode = IntegrationMode(mode)
            except ValueError as exc:
                valid = ", ".join(item.value for item in IntegrationMode)
                raise ValueError(f"Invalid mode: {mode}. Valid modes: {valid}") from exc
            self.state.mode = self.config.mode
            return self.state.mode

    def manual_apply(self, recommendation: dict[str, Any]) -> AdaptationResult:
        biometrics = self._get_current_biometrics()
        return self._apply_recommendation(recommendation, biometrics, automatic=False)

    def record_effectiveness(self, score: float) -> dict[str, Any]:
        with self._lock:
            self.state.effectiveness_scores.append(score)
            del self.state.effectiveness_scores[:-50]
            recommendation = self.state.pending_recommendation
            average = sum(self.state.effectiveness_scores) / len(self.state.effectiveness_scores)

        if recommendation is not None:
            service = self._arsis_service or get_arsis_service()
            service.record_effectiveness(
                user_id=str(recommendation.get("user_id", "auto_integration")),
                goal_or_protocol=str(
                    recommendation.get("protocol_name")
                    or recommendation.get("protocol")
                    or recommendation.get("goal", "unknown")
                ),
                score=score,
            )

        return {
            "status": "recorded",
            "score": round(score, 3),
            "average_effectiveness": round(average, 3),
            "samples": len(self.state.effectiveness_scores),
        }

    def get_status(self) -> dict[str, Any]:
        with self._lock:
            closedloop = self._closedloop or get_closedloop_compat_orchestrator(self._owner)
            current_parameters = closedloop.get_current_parameters()
            last_result = (
                None if self.state.last_result is None else self.state.last_result.to_dict()
            )
            average_effectiveness = (
                sum(self.state.effectiveness_scores) / len(self.state.effectiveness_scores)
                if self.state.effectiveness_scores
                else 0.0
            )
            return {
                "enabled": self.state.enabled,
                "mode": self.state.mode.value,
                "current_session_id": self.state.current_session_id,
                "adaptations_this_hour": self.state.adaptations_this_hour,
                "max_per_hour": self.config.max_adaptations_per_hour,
                "last_adaptation": (
                    None
                    if self.state.last_adaptation_time is None
                    else self.state.last_adaptation_time.isoformat()
                ),
                "pending_recommendation": self.state.pending_recommendation,
                "current_parameters": current_parameters,
                "closedloop_state": closedloop.state.value,
                "average_effectiveness": round(average_effectiveness, 3),
                "last_result": last_result,
                "config": {
                    "min_confidence": self.config.min_confidence_threshold,
                    "cooldown_seconds": self.config.cooldown_seconds,
                    "stress_threshold": self.config.stress_threshold,
                    "coherence_threshold": self.config.coherence_threshold,
                    "hrv_low_threshold": self.config.hrv_low_threshold,
                },
            }

    def check_and_adapt(self) -> AdaptationResult | None:
        with self._lock:
            if not self.state.enabled or self.state.mode is IntegrationMode.MANUAL:
                return None
            if not self._check_rate_limits() or not self._check_cooldown():
                return None

        biometrics = self._get_current_biometrics()
        if self.config.require_biometric_trigger and not self._check_biometric_triggers(biometrics):
            return None

        recommendations = self._get_arsis_recommendations(biometrics)
        qualifying = self._find_qualifying_recommendation(recommendations)
        if qualifying is None:
            return None

        return self._apply_recommendation(qualifying, biometrics, automatic=True)

    def _ensure_monitor_thread(self) -> None:
        if self._monitor_thread is not None and self._monitor_thread.is_alive():
            return
        self._stop_event.clear()
        self._monitor_thread = Thread(
            target=self._monitor_loop,
            name="fluctara-arsis-closedloop-bridge",
            daemon=True,
        )
        self._monitor_thread.start()

    def _monitor_loop(self) -> None:
        while not self._stop_event.wait(self.config.monitor_interval_seconds):
            try:
                self.check_and_adapt()
            except Exception:
                continue

    def _check_rate_limits(self) -> bool:
        now = datetime.now(UTC)
        if self.state.hour_start is None or (now - self.state.hour_start) >= timedelta(hours=1):
            self.state.hour_start = now
            self.state.adaptations_this_hour = 0
        return self.state.adaptations_this_hour < self.config.max_adaptations_per_hour

    def _check_cooldown(self) -> bool:
        if self.state.last_adaptation_time is None:
            return True
        elapsed = (datetime.now(UTC) - self.state.last_adaptation_time).total_seconds()
        return elapsed >= self.config.cooldown_seconds

    def _check_biometric_triggers(self, biometrics: dict[str, Any]) -> bool:
        stress = float(biometrics.get("stress_level", 0.0))
        coherence = float(biometrics.get("coherence", 1.0))
        hrv = float(biometrics.get("hrv_rmssd", 100.0))
        return (
            stress > self.config.stress_threshold
            or coherence < self.config.coherence_threshold
            or hrv < self.config.hrv_low_threshold
        )

    def _get_current_biometrics(self) -> dict[str, Any]:
        closedloop = self._closedloop or get_closedloop_compat_orchestrator(self._owner)
        status = closedloop.status_payload()
        signature = status.get("signature") or {}
        components = dict(signature.get("components") or {})
        return {
            "stress_level": float(signature.get("stress_level", 0.5)) * 100.0,
            "coherence": float(signature.get("coherence_index", 0.5)),
            "hrv_rmssd": float(components.get("hrv_rmssd", 40.0)),
            "heart_rate": float(components.get("heart_rate", 70.0)),
            "recovery_score": round(float(signature.get("recovery_state", 0.5)) * 100.0, 3),
            "body_battery": round(
                max(0.0, min(100.0, 100.0 - float(signature.get("stress_level", 0.5)) * 100.0)),
                3,
            ),
            "relaxation": float(signature.get("relaxation_index", 0.5)),
            "focus": float(signature.get("focus_index", 0.5)),
        }

    def _get_arsis_recommendations(self, biometrics: dict[str, Any]) -> list[dict[str, Any]]:
        service = self._arsis_service or get_arsis_service()
        response = service.get_recommendations(
            user_id="auto_integration",
            biometrics=biometrics,
            num_recommendations=3,
        )
        return list(response.get("recommendations") or [])

    def _find_qualifying_recommendation(
        self, recommendations: list[dict[str, Any]]
    ) -> dict[str, Any] | None:
        for recommendation in recommendations:
            confidence = float(recommendation.get("confidence", 0.0))
            if self.state.mode is IntegrationMode.FULL_AUTO and confidence >= 0.6:
                return recommendation
            if (
                self.state.mode is IntegrationMode.SEMI_AUTO
                and confidence >= self.config.min_confidence_threshold
            ):
                return recommendation
        return None

    def _apply_recommendation(
        self,
        recommendation: dict[str, Any],
        biometrics: dict[str, Any],
        *,
        automatic: bool,
    ) -> AdaptationResult:
        with self._lock:
            self.initialize()
            closedloop = self._closedloop or get_closedloop_compat_orchestrator(self._owner)
            if closedloop.state is LoopState.IDLE:
                closedloop.start()

            parameters_before = closedloop.get_current_parameters()
            trigger_metric, trigger_value, trigger_threshold, trigger_reason = (
                self._trigger_context(biometrics)
            )
            updates = self._parameter_updates(recommendation, parameters_before)
            confidence = float(recommendation.get("confidence", 0.0))
            source = "arsis_bridge_auto" if automatic else "arsis_bridge_manual"
            applied_decisions = closedloop.apply_external_parameters(
                updates,
                source=source,
                trigger_metric=trigger_metric,
                trigger_value=trigger_value,
                trigger_threshold=trigger_threshold,
                confidence_score=confidence,
                expected_effect=(
                    f"Apply ARSIS recommendation for {recommendation.get('goal', 'unknown')}"
                ),
                verification_metric=trigger_metric,
            )
            parameters_after = closedloop.get_current_parameters()
            applied_updates = {
                key: value
                for key, value in updates.items()
                if value is not None and parameters_before.get(key) != parameters_after.get(key)
            }
            result = AdaptationResult(
                success=bool(applied_decisions),
                recommendation_id=(
                    f"arsis_{'auto' if automatic else 'manual'}_"
                    f"{datetime.now(UTC).strftime('%H%M%S%f')}"
                ),
                applied_at=datetime.now(UTC),
                parameters_before=parameters_before,
                parameters_after=parameters_after,
                applied_updates=applied_updates,
                applied_decisions=applied_decisions,
                trigger_reason=trigger_reason,
                confidence=confidence,
                automatic=automatic,
                error_message=None if applied_decisions else "No parameters required updating",
            )

            if result.success:
                self.state.last_adaptation_time = result.applied_at
                self.state.adaptations_this_hour += 1
                self.state.pending_recommendation = {
                    **recommendation,
                    "user_id": recommendation.get("user_id", "auto_integration"),
                }
                self.state.last_result = result
                self.state.recent_results.append(result)
                del self.state.recent_results[:-20]

            return result

    def _trigger_context(self, biometrics: dict[str, Any]) -> tuple[str, float, float, str]:
        stress = float(biometrics.get("stress_level", 0.0))
        coherence = float(biometrics.get("coherence", 1.0))
        hrv = float(biometrics.get("hrv_rmssd", 100.0))
        if stress > self.config.stress_threshold:
            return (
                "stress_level",
                stress / 100.0,
                self.config.stress_threshold / 100.0,
                f"high_stress ({stress:.0f}%)",
            )
        if coherence < self.config.coherence_threshold:
            return (
                "coherence_index",
                coherence,
                self.config.coherence_threshold,
                f"low_coherence ({coherence:.2f})",
            )
        if hrv < self.config.hrv_low_threshold:
            return (
                "hrv_rmssd",
                hrv,
                self.config.hrv_low_threshold,
                f"low_hrv ({hrv:.0f}ms)",
            )
        return ("coherence_index", coherence, self.config.coherence_threshold, "manual_apply")

    def _parameter_updates(
        self,
        recommendation: dict[str, Any],
        parameters_before: dict[str, Any],
    ) -> dict[str, float | None]:
        current_frequency = float(parameters_before.get("primary_frequency", 10.0))
        recommended_frequency = float(recommendation.get("frequency_hz", current_frequency))
        delta = recommended_frequency - current_frequency
        if abs(delta) > self.config.max_frequency_change:
            recommended_frequency = current_frequency + (
                self.config.max_frequency_change if delta > 0 else -self.config.max_frequency_change
            )
        recommended_frequency = max(
            self.config.min_frequency,
            min(self.config.max_frequency, recommended_frequency),
        )

        goal = str(recommendation.get("goal", "focus"))
        confidence = float(recommendation.get("confidence", 0.0))
        amplitude = float(parameters_before.get("amplitude", 0.7))
        if goal in {"relaxation", "stress_relief", "sleep", "meditation"}:
            amplitude = max(0.35, 0.55 + confidence * 0.1)
        elif goal in {"focus", "cognitive_enhancement", "energy", "gamma_stimulation"}:
            amplitude = min(0.9, 0.62 + confidence * 0.2)

        updates: dict[str, float | None] = {
            "primary_frequency": round(recommended_frequency, 3),
            "amplitude": round(amplitude, 3),
        }
        if goal in {"gamma_stimulation", "cognitive_enhancement"}:
            updates["secondary_frequency"] = 40.0
        return updates


# Per-owner bridges, keyed by the authenticated token subject. Each bridge holds
# its own automation state (enabled flag, session id, pending recommendation,
# effectiveness history) and drives the same-owner closed loop, so no user's
# automation is reachable or disruptable through another user's token.
# owner=None keeps a single shared bridge for direct/unit callers.
_bridges: dict[str | None, ARSISClosedLoopBridge] = {}


def get_arsis_closedloop_bridge(owner: str | None = None) -> ARSISClosedLoopBridge:
    bridge = _bridges.get(owner)
    if bridge is None:
        bridge = ARSISClosedLoopBridge(owner=owner)
        _bridges[owner] = bridge
    return bridge
