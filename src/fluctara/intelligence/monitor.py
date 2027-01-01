# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2027 Miroslav Šotek. All rights reserved.
# © Code 2020–2027 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Monitor
"""Continuous biometric monitor — real-time alerting and trend detection.

Threshold-based alerts with adaptive baselines. Trend analysis over
sliding windows: improving/declining/stable classification.

Rust path: get_trends → py_trend_metrics for slope + pct_change computation.
"""

from __future__ import annotations

import time
import uuid
from collections.abc import Callable
from dataclasses import dataclass, field
from enum import StrEnum
from typing import TYPE_CHECKING, Any

from fluctara.intelligence.continuous_monitor_compat import MonitorSessions

if TYPE_CHECKING:
    from fluctara_engine import py_trend_metrics as _rust_trend
else:
    try:
        from fluctara_engine import py_trend_metrics as _rust_trend
    except ImportError:
        _rust_trend = None

_HAS_RUST = _rust_trend is not None


class AlertLevel(StrEnum):
    """Severity of a threshold alert."""

    INFO = "info"
    WARNING = "warning"
    CRITICAL = "critical"


class TrendDirection(StrEnum):
    """Direction of a metric over a session, per that metric's good direction."""

    IMPROVING = "improving"
    STABLE = "stable"
    DECLINING = "declining"


THRESHOLDS: dict[str, dict[str, float | str]] = {
    "hrv_sdnn": {"warning": 20.0, "critical": 10.0, "direction": "below"},
    "heart_rate": {"warning": 100.0, "critical": 120.0, "direction": "above"},
    "stress_level": {"warning": 70.0, "critical": 85.0, "direction": "above"},
}

# Trend thresholds: % change considered significant
TREND_THRESHOLDS = {
    "hrv_sdnn": {"improving": 5.0, "declining": -5.0},
    "hrv_rmssd": {"improving": 5.0, "declining": -5.0},
    "heart_rate": {"improving": -3.0, "declining": 3.0},
    "stress_level": {"improving": -5.0, "declining": 5.0},
    "coherence": {"improving": 5.0, "declining": -5.0},
}


@dataclass
class BiometricSample:
    """One monitoring sample; a metric left at 0 counts as not measured."""

    timestamp: float
    source: str
    hrv_sdnn: float = 0.0
    hrv_rmssd: float = 0.0
    heart_rate: float = 0.0
    stress_level: float = 0.0
    coherence: float = 0.0
    respiratory_rate: float = 0.0


@dataclass
class Alert:
    """A threshold crossing: metric, value, threshold, level and whether acknowledged."""

    alert_id: str
    level: AlertLevel
    metric: str
    value: float
    threshold: float
    message: str
    timestamp: float
    acknowledged: bool = False


@dataclass
class TrendResult:
    """A metric's change in percent from its first three to its last three samples."""

    metric: str
    direction: TrendDirection
    change_pct: float
    start_value: float
    current_value: float


@dataclass
class MonitoringSession:
    """A user's monitoring session: samples, alerts, whether active, monotonic start time."""

    session_id: str
    user_id: str
    samples: list[BiometricSample] = field(default_factory=list)
    alerts: list[Alert] = field(default_factory=list)
    is_active: bool = True
    started_at: float = 0.0


def _classify_trend(change: float, improving_at: float, declining_at: float) -> TrendDirection:
    """Classify a percentage change against directional trend thresholds.

    A metric's polarity lives in the *signs* of its thresholds. When ``improving``
    sits above ``declining`` the metric gets better as it rises (HRV, coherence);
    when ``improving`` sits below ``declining`` it gets better as it falls (heart
    rate, stress). Honouring that polarity is what stops a falling heart rate from
    being read as "declining" — a fixed ``change >= improving`` comparison only
    holds for higher-is-better metrics and inverts the verdict for the rest.
    """
    if improving_at >= declining_at:  # higher value is better
        if change >= improving_at:
            return TrendDirection.IMPROVING
        if change <= declining_at:
            return TrendDirection.DECLINING
    else:  # lower value is better (thresholds inverted)
        if change <= improving_at:
            return TrendDirection.IMPROVING
        if change >= declining_at:
            return TrendDirection.DECLINING
    return TrendDirection.STABLE


class ContinuousMonitor(MonitorSessions):
    """Monitors biometric samples per session: threshold alerts, trends and callbacks."""

    def __init__(self) -> None:
        """Start with no sessions and no callbacks."""
        super().__init__()
        self._sessions: dict[str, MonitoringSession] = {}
        self._callbacks: list[Callable[[str, BiometricSample, list[Alert]], Any]] = []

    def start_session(self, user_id: str) -> MonitoringSession:
        """Start an active monitoring session for ``user_id``."""
        session = MonitoringSession(
            session_id=uuid.uuid4().hex[:12],
            user_id=user_id,
            started_at=time.monotonic(),
        )

        def save_session() -> None:
            self._sessions[session.session_id] = session

        self._write(save_session)
        return session

    def _owned(self, session_id: str, user_id: str | None) -> MonitoringSession | None:
        """Resolve a session, enforcing ownership when a caller is supplied.

        ``user_id=None`` is the unscoped internal path (direct engine callers and
        the getters' own recursive ``get_trends`` calls); when a caller *is*
        supplied it only ever resolves its own session, so a foreign id is
        indistinguishable from a missing one — no cross-user read or write, and no
        existence oracle.
        """
        session = self._sessions.get(session_id)
        if session is None or (user_id is not None and session.user_id != user_id):
            return None
        return session

    def add_sample(
        self, session_id: str, sample: BiometricSample, user_id: str | None = None
    ) -> list[Alert]:
        """Add a sample to an active session, raise its threshold alerts and run the callbacks."""
        session = self._owned(session_id, user_id)
        if not session or not session.is_active:
            return []
        new_alerts = self._check_thresholds(sample)

        def save_sample() -> None:
            session.samples.append(sample)
            session.alerts.extend(new_alerts)
            for cb in self._callbacks:
                cb(session_id, sample, new_alerts)

        self._write(save_sample)
        return new_alerts

    def get_trends(self, session_id: str, user_id: str | None = None) -> list[TrendResult]:
        """Return the trend of each metric with at least six measured samples."""
        session = self._owned(session_id, user_id)
        if not session or len(session.samples) < 6:
            return []
        results = []
        for metric in TREND_THRESHOLDS:
            values = [getattr(s, metric, 0) for s in session.samples if getattr(s, metric, 0) > 0]
            if len(values) < 6:
                continue
            start = sum(values[:3]) / 3
            current = sum(values[-3:]) / 3
            if _HAS_RUST:
                _slope, change = _rust_trend(values, 3)
            else:
                change = (current - start) / start * 100
            thresholds = TREND_THRESHOLDS[metric]
            direction = _classify_trend(change, thresholds["improving"], thresholds["declining"])
            results.append(
                TrendResult(metric, direction, round(change, 1), round(start, 2), round(current, 2))
            )
        return results

    def get_state(self, session_id: str, user_id: str | None = None) -> dict[str, Any]:
        """Return the latest sample, trends and unacknowledged alerts, or ``{"error": ...}``."""
        session = self._owned(session_id, user_id)
        if not session:
            return {"error": "not found"}
        latest = session.samples[-1] if session.samples else None
        trends = self.get_trends(session_id)
        active_alerts = [a for a in session.alerts if not a.acknowledged]
        return {
            "session_id": session.session_id,
            "sample_count": len(session.samples),
            "latest": {
                "hrv_sdnn": latest.hrv_sdnn,
                "heart_rate": latest.heart_rate,
                "stress_level": latest.stress_level,
                "coherence": latest.coherence,
            }
            if latest
            else None,
            "trends": [
                {"metric": t.metric, "direction": t.direction.value, "change_pct": t.change_pct}
                for t in trends
            ],
            "active_alerts": len(active_alerts),
            "elapsed_s": round(time.monotonic() - session.started_at, 1),
        }

    def stop_session(self, session_id: str, user_id: str | None = None) -> dict[str, Any]:
        """End the session and return its summary, or ``{"error": "not found"}``."""
        session = self._owned(session_id, user_id)
        if not session:
            return {"error": "not found"}

        def complete() -> None:
            session.is_active = False

        elapsed = time.monotonic() - session.started_at
        trends = self.get_trends(session_id)
        self._write(complete)
        return {
            "session_id": session.session_id,
            "duration_s": round(elapsed, 1),
            "total_samples": len(session.samples),
            "total_alerts": len(session.alerts),
            "trends": [
                {"metric": t.metric, "direction": t.direction.value, "change_pct": t.change_pct}
                for t in trends
            ],
        }

    def has_readings(self, owner: str) -> bool:
        """Say whether this account has any active or completed sessions."""
        return any(s.user_id == owner for s in tuple(self._sessions.values()))

    def _clear(self, owner: str) -> int:
        """Remove this account's sessions together with their samples and alerts."""
        owned = [sid for sid, s in tuple(self._sessions.items()) if s.user_id == owner]
        for sid in owned:
            del self._sessions[sid]
        return len(owned)

    def acknowledge_alert(self, session_id: str, alert_id: str, user_id: str | None = None) -> bool:
        """Mark an alert of the session acknowledged; ``False`` when either is not found."""
        session = self._owned(session_id, user_id)
        if not session:
            return False
        for alert in session.alerts:
            if alert.alert_id == alert_id:

                def acknowledge(target: Alert = alert) -> None:
                    target.acknowledged = True

                self._write(acknowledge)
                return True
        return False

    def on_sample(self, callback: Callable[[str, BiometricSample, list[Alert]], Any]) -> None:
        """Call ``callback(session_id, sample, new_alerts)`` after every accepted sample."""
        self._callbacks.append(callback)

    def _check_thresholds(self, sample: BiometricSample) -> list[Alert]:
        alerts = []
        for metric, config in THRESHOLDS.items():
            value = getattr(sample, metric, None)
            if value is None or value == 0:
                continue
            for level_name in ("critical", "warning"):
                threshold = float(config[level_name])
                triggered = (
                    value < threshold if config["direction"] == "below" else value > threshold
                )
                if triggered:
                    alerts.append(
                        Alert(
                            alert_id=uuid.uuid4().hex[:8],
                            level=AlertLevel.CRITICAL
                            if level_name == "critical"
                            else AlertLevel.WARNING,
                            metric=metric,
                            value=round(value, 2),
                            threshold=threshold,
                            message=(
                                f"{metric} {config['direction']} "
                                f"{level_name} threshold: {value:.1f} vs {threshold}"
                            ),
                            timestamp=sample.timestamp,
                        )
                    )
                    break
        return alerts
