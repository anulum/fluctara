# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Continuous Monitor Compatibility
"""Standalone-compatible continuous monitoring service."""

from __future__ import annotations

import math
import uuid
from collections.abc import Sequence
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from enum import StrEnum
from typing import Any

DEFAULT_THRESHOLDS = {
    "hrv_low_warning": 20.0,
    "hrv_low_critical": 10.0,
    "hr_high_warning": 100.0,
    "hr_high_critical": 120.0,
    "hr_low_warning": 45.0,
    "hr_low_critical": 40.0,
    "stress_high_warning": 70.0,
    "stress_high_critical": 85.0,
}


class DataSource(StrEnum):
    APPLE_WATCH = "apple_watch"
    GARMIN = "garmin"
    WHOOP = "whoop"
    EEG = "eeg"
    MANUAL = "manual"


class MonitoringState(StrEnum):
    IDLE = "idle"
    BASELINE = "baseline"
    ACTIVE = "active"
    PAUSED = "paused"
    COMPLETED = "completed"


class AlertLevel(StrEnum):
    INFO = "info"
    WARNING = "warning"
    CRITICAL = "critical"


class TrendDirection(StrEnum):
    IMPROVING = "improving"
    STABLE = "stable"
    DECLINING = "declining"


def _now() -> datetime:
    return datetime.now(UTC)


def _iso(value: datetime) -> str:
    return value.astimezone(UTC).isoformat()


try:
    from fluctara_engine import py_std_dev as _rust_std_dev
    from fluctara_engine import py_weighted_effectiveness_mean as _rust_mean

    _HAS_RUST = True
except ImportError:
    _HAS_RUST = False


def _mean(values: list[float]) -> float:
    if not values:
        return 0.0
    if _HAS_RUST:
        return float(_rust_mean(values, [1.0] * len(values)))
    return sum(values) / len(values)


def _std(values: list[float]) -> float:
    if len(values) < 2:
        return 0.0
    if _HAS_RUST:
        return float(_rust_std_dev(values))
    mean_value = _mean(values)
    variance = sum((item - mean_value) ** 2 for item in values) / len(values)
    return math.sqrt(variance)


@dataclass
class BiometricSample:
    timestamp: datetime
    source: DataSource
    hrv_sdnn: float | None = None
    hrv_rmssd: float | None = None
    heart_rate: float | None = None
    stress_level: float | None = None
    coherence: float | None = None
    respiratory_rate: float | None = None

    def to_dict(self) -> dict[str, Any]:
        return {
            "timestamp": _iso(self.timestamp),
            "source": self.source.value,
            "hrv_sdnn": self.hrv_sdnn,
            "hrv_rmssd": self.hrv_rmssd,
            "heart_rate": self.heart_rate,
            "stress_level": self.stress_level,
            "coherence": self.coherence,
            "respiratory_rate": self.respiratory_rate,
        }


@dataclass
class BaselineMetrics:
    user_id: str
    avg_hrv_sdnn: float
    avg_hrv_rmssd: float
    avg_heart_rate: float
    avg_stress: float
    hrv_std: float
    hr_std: float
    sample_count: int
    last_updated: datetime = field(default_factory=_now)

    def to_dict(self) -> dict[str, Any]:
        return {
            "user_id": self.user_id,
            "avg_hrv_sdnn": round(self.avg_hrv_sdnn, 2),
            "avg_hrv_rmssd": round(self.avg_hrv_rmssd, 2),
            "avg_heart_rate": round(self.avg_heart_rate, 1),
            "avg_stress": round(self.avg_stress, 1),
            "hrv_std": round(self.hrv_std, 2),
            "hr_std": round(self.hr_std, 2),
            "sample_count": self.sample_count,
            "last_updated": _iso(self.last_updated),
        }


@dataclass
class MonitoringAlert:
    alert_id: str
    timestamp: datetime
    level: AlertLevel
    metric: str
    value: float
    threshold: float
    message: str
    acknowledged: bool = False

    def to_dict(self) -> dict[str, Any]:
        return {
            "alert_id": self.alert_id,
            "timestamp": _iso(self.timestamp),
            "level": self.level.value,
            "metric": self.metric,
            "value": round(self.value, 2),
            "threshold": round(self.threshold, 2),
            "message": self.message,
            "acknowledged": self.acknowledged,
        }


@dataclass
class TrendAnalysis:
    metric: str
    direction: TrendDirection
    change_percent: float
    start_value: float
    current_value: float
    window_minutes: int
    significance: str

    def to_dict(self) -> dict[str, Any]:
        return {
            "metric": self.metric,
            "direction": self.direction.value,
            "change_percent": round(self.change_percent, 1),
            "start_value": round(self.start_value, 2),
            "current_value": round(self.current_value, 2),
            "window_minutes": self.window_minutes,
            "significance": self.significance,
        }


@dataclass
class MonitoringSession:
    session_id: str
    user_id: str
    ccw_session_id: str | None
    start_time: datetime
    state: MonitoringState
    sources: list[DataSource]
    samples: list[BiometricSample] = field(default_factory=list)
    alerts: list[MonitoringAlert] = field(default_factory=list)
    baseline: BaselineMetrics | None = None
    end_time: datetime | None = None
    summary: dict[str, Any] | None = None

    def to_dict(self) -> dict[str, Any]:
        return {
            "session_id": self.session_id,
            "user_id": self.user_id,
            "ccw_session_id": self.ccw_session_id,
            "start_time": _iso(self.start_time),
            "state": self.state.value,
            "sources": [item.value for item in self.sources],
            "sample_count": len(self.samples),
            "alert_count": len(self.alerts),
            "has_baseline": self.baseline is not None,
            "end_time": _iso(self.end_time) if self.end_time else None,
            "summary": self.summary,
        }


class TrendAnalyzer:
    def __init__(self, window_minutes: int = 5) -> None:
        self.window_minutes = window_minutes

    def analyze_hrv_trend(
        self, samples: list[BiometricSample], baseline: BaselineMetrics | None = None
    ) -> TrendAnalysis:
        del baseline
        hrv_values = [sample.hrv_sdnn for sample in samples if sample.hrv_sdnn is not None]
        return self._analyze(
            "hrv_sdnn",
            hrv_values,
            improving_threshold=5.0,
            declining_threshold=-5.0,
            moderate_threshold=10.0,
            significant_threshold=20.0,
        )

    def analyze_hr_trend(self, samples: list[BiometricSample]) -> TrendAnalysis:
        hr_values = [sample.heart_rate for sample in samples if sample.heart_rate is not None]
        return self._analyze(
            "heart_rate",
            hr_values,
            improving_threshold=-3.0,
            declining_threshold=3.0,
            moderate_threshold=7.0,
            significant_threshold=15.0,
            lower_is_better=True,
        )

    def analyze_stress_trend(self, samples: list[BiometricSample]) -> TrendAnalysis:
        stress_values = [
            sample.stress_level for sample in samples if sample.stress_level is not None
        ]
        return self._analyze(
            "stress_level",
            stress_values,
            improving_threshold=-5.0,
            declining_threshold=5.0,
            moderate_threshold=12.0,
            significant_threshold=25.0,
            lower_is_better=True,
        )

    def _analyze(
        self,
        metric: str,
        values: Sequence[float | None],
        improving_threshold: float,
        declining_threshold: float,
        moderate_threshold: float,
        significant_threshold: float,
        lower_is_better: bool = False,
    ) -> TrendAnalysis:
        filtered = [float(item) for item in values if item is not None]
        if len(filtered) < 2:
            value = filtered[-1] if filtered else 0.0
            return TrendAnalysis(
                metric=metric,
                direction=TrendDirection.STABLE,
                change_percent=0.0,
                start_value=value,
                current_value=value,
                window_minutes=self.window_minutes,
                significance="minimal",
            )

        start_window = filtered[: min(3, len(filtered))]
        end_window = filtered[-min(3, len(filtered)) :]
        start_value = _mean(start_window)
        current_value = _mean(end_window)
        change_percent = (
            ((current_value - start_value) / start_value * 100.0) if start_value > 0 else 0.0
        )

        if lower_is_better:
            if change_percent < improving_threshold:
                direction = TrendDirection.IMPROVING
            elif change_percent > declining_threshold:
                direction = TrendDirection.DECLINING
            else:
                direction = TrendDirection.STABLE
        else:
            if change_percent > improving_threshold:
                direction = TrendDirection.IMPROVING
            elif change_percent < declining_threshold:
                direction = TrendDirection.DECLINING
            else:
                direction = TrendDirection.STABLE

        magnitude = abs(change_percent)
        if magnitude > significant_threshold:
            significance = "significant"
        elif magnitude > moderate_threshold:
            significance = "moderate"
        else:
            significance = "minimal"

        return TrendAnalysis(
            metric=metric,
            direction=direction,
            change_percent=change_percent,
            start_value=start_value,
            current_value=current_value,
            window_minutes=self.window_minutes,
            significance=significance,
        )


class AlertManager:
    def __init__(
        self,
        thresholds: dict[str, float] | None = None,
        baseline: BaselineMetrics | None = None,
    ) -> None:
        self.thresholds = dict(DEFAULT_THRESHOLDS if thresholds is None else thresholds)
        self.baseline = baseline
        if baseline is not None:
            self.update_baseline(baseline)

    def update_baseline(self, baseline: BaselineMetrics) -> None:
        self.baseline = baseline
        self.thresholds["hrv_low_warning"] = max(
            10.0, baseline.avg_hrv_sdnn - 1.5 * baseline.hrv_std
        )
        self.thresholds["hrv_low_critical"] = max(
            5.0, baseline.avg_hrv_sdnn - 2.5 * baseline.hrv_std
        )
        self.thresholds["hr_high_warning"] = max(
            DEFAULT_THRESHOLDS["hr_high_warning"],
            baseline.avg_heart_rate + 2.0 * max(5.0, baseline.hr_std),
        )
        self.thresholds["hr_high_critical"] = max(
            DEFAULT_THRESHOLDS["hr_high_critical"],
            baseline.avg_heart_rate + 3.0 * max(5.0, baseline.hr_std),
        )

    def check_sample(self, sample: BiometricSample) -> list[MonitoringAlert]:
        alerts: list[MonitoringAlert] = []

        if sample.hrv_sdnn is not None:
            if sample.hrv_sdnn < self.thresholds["hrv_low_critical"]:
                alerts.append(
                    self._create_alert(
                        AlertLevel.CRITICAL,
                        "hrv_sdnn",
                        sample.hrv_sdnn,
                        self.thresholds["hrv_low_critical"],
                        "HRV critically low - consider stopping session",
                    )
                )
            elif sample.hrv_sdnn < self.thresholds["hrv_low_warning"]:
                alerts.append(
                    self._create_alert(
                        AlertLevel.WARNING,
                        "hrv_sdnn",
                        sample.hrv_sdnn,
                        self.thresholds["hrv_low_warning"],
                        "HRV below normal range",
                    )
                )

        if sample.heart_rate is not None:
            if sample.heart_rate > self.thresholds["hr_high_critical"]:
                alerts.append(
                    self._create_alert(
                        AlertLevel.CRITICAL,
                        "heart_rate",
                        sample.heart_rate,
                        self.thresholds["hr_high_critical"],
                        "Heart rate critically elevated",
                    )
                )
            elif sample.heart_rate > self.thresholds["hr_high_warning"]:
                alerts.append(
                    self._create_alert(
                        AlertLevel.WARNING,
                        "heart_rate",
                        sample.heart_rate,
                        self.thresholds["hr_high_warning"],
                        "Heart rate elevated",
                    )
                )
            elif sample.heart_rate < self.thresholds["hr_low_critical"]:
                alerts.append(
                    self._create_alert(
                        AlertLevel.CRITICAL,
                        "heart_rate",
                        sample.heart_rate,
                        self.thresholds["hr_low_critical"],
                        "Heart rate critically low",
                    )
                )
            elif sample.heart_rate < self.thresholds["hr_low_warning"]:
                alerts.append(
                    self._create_alert(
                        AlertLevel.WARNING,
                        "heart_rate",
                        sample.heart_rate,
                        self.thresholds["hr_low_warning"],
                        "Heart rate below normal",
                    )
                )

        if sample.stress_level is not None:
            if sample.stress_level > self.thresholds["stress_high_critical"]:
                alerts.append(
                    self._create_alert(
                        AlertLevel.CRITICAL,
                        "stress_level",
                        sample.stress_level,
                        self.thresholds["stress_high_critical"],
                        "Stress level critically high",
                    )
                )
            elif sample.stress_level > self.thresholds["stress_high_warning"]:
                alerts.append(
                    self._create_alert(
                        AlertLevel.WARNING,
                        "stress_level",
                        sample.stress_level,
                        self.thresholds["stress_high_warning"],
                        "Elevated stress detected",
                    )
                )

        return alerts

    def acknowledge_alert(self, session_alerts: list[MonitoringAlert], alert_id: str) -> bool:
        for alert in session_alerts:
            if alert.alert_id == alert_id:
                alert.acknowledged = True
                return True
        return False

    def _create_alert(
        self,
        level: AlertLevel,
        metric: str,
        value: float,
        threshold: float,
        message: str,
    ) -> MonitoringAlert:
        return MonitoringAlert(
            alert_id=uuid.uuid4().hex[:8],
            timestamp=_now(),
            level=level,
            metric=metric,
            value=value,
            threshold=threshold,
            message=message,
        )


class DataAggregator:
    def __init__(self) -> None:
        self._source_weights = {
            DataSource.APPLE_WATCH: 1.0,
            DataSource.GARMIN: 1.0,
            DataSource.WHOOP: 1.0,
            DataSource.EEG: 0.8,
            DataSource.MANUAL: 0.5,
        }

    def aggregate_samples(
        self,
        samples: list[BiometricSample],
        window_seconds: int = 60,
    ) -> BiometricSample:
        if not samples:
            return BiometricSample(timestamp=_now(), source=DataSource.MANUAL)

        cutoff = _now() - timedelta(seconds=window_seconds)
        recent = [sample for sample in samples if sample.timestamp >= cutoff]
        if not recent:
            recent = samples[-5:]

        source_counts: dict[DataSource, int] = {}
        for sample in recent:
            source_counts[sample.source] = source_counts.get(sample.source, 0) + 1
        primary_source = (
            max(source_counts, key=lambda src: source_counts[src])
            if source_counts
            else DataSource.MANUAL
        )

        return BiometricSample(
            timestamp=_now(),
            source=primary_source,
            hrv_sdnn=self._weighted_avg(recent, "hrv_sdnn"),
            hrv_rmssd=self._weighted_avg(recent, "hrv_rmssd"),
            heart_rate=self._weighted_avg(recent, "heart_rate"),
            stress_level=self._weighted_avg(recent, "stress_level"),
            coherence=self._weighted_avg(recent, "coherence"),
            respiratory_rate=self._weighted_avg(recent, "respiratory_rate"),
        )

    def _weighted_avg(self, samples: list[BiometricSample], field_name: str) -> float | None:
        weighted_sum = 0.0
        total_weight = 0.0
        for sample in samples:
            value = getattr(sample, field_name)
            if value is None:
                continue
            weight = self._source_weights.get(sample.source, 0.5)
            weighted_sum += float(value) * weight
            total_weight += weight
        if total_weight == 0:
            return None
        return weighted_sum / total_weight


class SessionSummaryGenerator:
    def generate(
        self,
        session: MonitoringSession,
        trend_analyzer: TrendAnalyzer,
    ) -> dict[str, Any]:
        if not session.samples:
            return {"valid": False, "message": "No data collected"}

        duration_seconds = ((session.end_time or _now()) - session.start_time).total_seconds()
        hrv_values = [sample.hrv_sdnn for sample in session.samples if sample.hrv_sdnn is not None]
        hr_values = [
            sample.heart_rate for sample in session.samples if sample.heart_rate is not None
        ]
        stress_values = [
            sample.stress_level for sample in session.samples if sample.stress_level is not None
        ]

        hrv_trend = trend_analyzer.analyze_hrv_trend(session.samples, session.baseline)
        hr_trend = trend_analyzer.analyze_hr_trend(session.samples)
        stress_trend = trend_analyzer.analyze_stress_trend(session.samples)

        summary: dict[str, Any] = {
            "valid": True,
            "duration_seconds": round(duration_seconds, 1),
            "duration_minutes": round(duration_seconds / 60.0, 2),
            "sample_count": len(session.samples),
            "sources_used": sorted({sample.source.value for sample in session.samples}),
            "alert_count": len(session.alerts),
            "critical_alerts": len(
                [alert for alert in session.alerts if alert.level is AlertLevel.CRITICAL]
            ),
        }

        if hrv_values:
            summary["hrv"] = {
                "avg_sdnn": round(_mean(hrv_values), 2),
                "min_sdnn": round(min(hrv_values), 2),
                "max_sdnn": round(max(hrv_values), 2),
                "start_value": round(hrv_values[0], 2),
                "end_value": round(hrv_values[-1], 2),
                "trend": hrv_trend.to_dict(),
            }
        if hr_values:
            summary["heart_rate"] = {
                "avg_bpm": round(_mean(hr_values), 1),
                "min_bpm": round(min(hr_values), 1),
                "max_bpm": round(max(hr_values), 1),
                "start_value": round(hr_values[0], 1),
                "end_value": round(hr_values[-1], 1),
                "trend": hr_trend.to_dict(),
            }
        if stress_values:
            summary["stress"] = {
                "avg_level": round(_mean(stress_values), 1),
                "min_level": round(min(stress_values), 1),
                "max_level": round(max(stress_values), 1),
                "start_value": round(stress_values[0], 1),
                "end_value": round(stress_values[-1], 1),
                "trend": stress_trend.to_dict(),
            }

        summary["effectiveness"] = self._assess_effectiveness(hrv_trend, hr_trend, stress_trend)
        return summary

    def _assess_effectiveness(
        self,
        hrv_trend: TrendAnalysis,
        hr_trend: TrendAnalysis,
        stress_trend: TrendAnalysis,
    ) -> dict[str, Any]:
        score = 50
        factors: list[str] = []

        if hrv_trend.direction is TrendDirection.IMPROVING:
            score += 15
            factors.append("HRV improved")
        elif hrv_trend.direction is TrendDirection.DECLINING:
            score -= 10
            factors.append("HRV declined")

        if hr_trend.direction is TrendDirection.IMPROVING:
            score += 15
            factors.append("Heart rate decreased")
        elif hr_trend.direction is TrendDirection.DECLINING:
            score -= 10
            factors.append("Heart rate increased")

        if stress_trend.direction is TrendDirection.IMPROVING:
            score += 20
            factors.append("Stress reduced")
        elif stress_trend.direction is TrendDirection.DECLINING:
            score -= 15
            factors.append("Stress increased")

        score = max(0, min(100, score))
        if score >= 70:
            rating = "excellent"
        elif score >= 50:
            rating = "good"
        elif score >= 30:
            rating = "moderate"
        else:
            rating = "limited"
        return {"score": score, "rating": rating, "factors": factors}


class ContinuousMonitorCompatibilityService:
    def __init__(self) -> None:
        self.sessions: dict[str, MonitoringSession] = {}
        self.baselines: dict[str, BaselineMetrics] = {}
        self.trend_analyzer = TrendAnalyzer()
        self.aggregator = DataAggregator()
        self.summary_generator = SessionSummaryGenerator()
        self._alert_managers: dict[str, AlertManager] = {}

    def status(self) -> dict[str, Any]:
        active_sessions = len(
            [
                session
                for session in self.sessions.values()
                if session.state is MonitoringState.ACTIVE
            ]
        )
        return {
            "service": "continuous_monitor",
            "version": "1.0.0",
            "active_sessions": active_sessions,
            "total_sessions": len(self.sessions),
            "baselines_stored": len(self.baselines),
            "features": [
                "multi_source_aggregation",
                "real_time_trends",
                "adaptive_alerts",
                "session_summaries",
                "baseline_tracking",
            ],
        }

    def start_session(
        self,
        user_id: str,
        sources: list[str],
        ccw_session_id: str | None = None,
    ) -> dict[str, Any]:
        data_sources = [DataSource(source) for source in sources]
        session = MonitoringSession(
            session_id=uuid.uuid4().hex,
            user_id=user_id,
            ccw_session_id=ccw_session_id,
            start_time=_now(),
            state=MonitoringState.ACTIVE,
            sources=data_sources,
            baseline=self.baselines.get(user_id),
        )
        self.sessions[session.session_id] = session
        self._alert_managers[session.session_id] = AlertManager(baseline=session.baseline)
        return session.to_dict()

    def add_sample(
        self, session_id: str, sample_data: dict[str, Any], owner: str | None = None
    ) -> dict[str, Any]:
        session = self._require_session(session_id, owner)
        source = DataSource(sample_data.get("source", DataSource.MANUAL.value))
        sample = self._normalise_sample(source, sample_data, session.baseline)
        session.samples.append(sample)

        alert_manager = self._alert_managers[session_id]
        alerts = alert_manager.check_sample(sample)
        session.alerts.extend(alerts)
        return {
            "sample_added": True,
            "sample_count": len(session.samples),
            "alerts": [alert.to_dict() for alert in alerts],
        }

    def get_session_state(self, session_id: str, owner: str | None = None) -> dict[str, Any]:
        session = self._require_session(session_id, owner)
        recent_samples = session.samples[-30:] if session.samples else []
        aggregated = self.aggregator.aggregate_samples(recent_samples)
        hrv_trend = self.trend_analyzer.analyze_hrv_trend(recent_samples, session.baseline)
        hr_trend = self.trend_analyzer.analyze_hr_trend(recent_samples)
        stress_trend = self.trend_analyzer.analyze_stress_trend(recent_samples)
        return {
            "session": session.to_dict(),
            "current_metrics": aggregated.to_dict(),
            "trends": {
                "hrv": hrv_trend.to_dict(),
                "heart_rate": hr_trend.to_dict(),
                "stress": stress_trend.to_dict(),
            },
            "recent_alerts": [alert.to_dict() for alert in session.alerts[-5:]],
        }

    def stop_session(self, session_id: str, owner: str | None = None) -> dict[str, Any]:
        session = self._require_session(session_id, owner)
        session.end_time = _now()
        session.state = MonitoringState.COMPLETED
        session.summary = self.summary_generator.generate(session, self.trend_analyzer)
        self._alert_managers.pop(session_id, None)
        return session.to_dict()

    def set_baseline(self, user_id: str, baseline_data: dict[str, Any]) -> dict[str, Any]:
        baseline = BaselineMetrics(
            user_id=user_id,
            avg_hrv_sdnn=float(baseline_data.get("avg_hrv_sdnn", 50.0)),
            avg_hrv_rmssd=float(baseline_data.get("avg_hrv_rmssd", 40.0)),
            avg_heart_rate=float(baseline_data.get("avg_heart_rate", 70.0)),
            avg_stress=float(baseline_data.get("avg_stress", 35.0)),
            hrv_std=float(baseline_data.get("hrv_std", 15.0)),
            hr_std=float(baseline_data.get("hr_std", 10.0)),
            sample_count=int(baseline_data.get("sample_count", 0)),
        )
        self.baselines[user_id] = baseline
        for session in self.sessions.values():
            if session.user_id != user_id:
                continue
            session.baseline = baseline
            if session.session_id in self._alert_managers:
                self._alert_managers[session.session_id].update_baseline(baseline)
        return baseline.to_dict()

    def get_baseline(self, user_id: str) -> dict[str, Any]:
        baseline = self.baselines.get(user_id)
        if baseline is None:
            return {"valid": False, "message": "No baseline set"}
        return baseline.to_dict()

    def calculate_baseline_from_history(
        self,
        user_id: str,
        samples: list[dict[str, Any]],
    ) -> dict[str, Any]:
        hrv_values = [
            float(item["hrv_sdnn"]) for item in samples if item.get("hrv_sdnn") is not None
        ]
        hr_values = [
            float(item["heart_rate"]) for item in samples if item.get("heart_rate") is not None
        ]
        stress_values = [
            float(item["stress_level"]) for item in samples if item.get("stress_level") is not None
        ]
        baseline_data = {
            "avg_hrv_sdnn": _mean(hrv_values) if hrv_values else 50.0,
            "avg_hrv_rmssd": (_mean(hrv_values) * 0.8) if hrv_values else 40.0,
            "avg_heart_rate": _mean(hr_values) if hr_values else 70.0,
            "avg_stress": _mean(stress_values) if stress_values else 35.0,
            "hrv_std": _std(hrv_values) if len(hrv_values) > 1 else 15.0,
            "hr_std": _std(hr_values) if len(hr_values) > 1 else 10.0,
            "sample_count": len(samples),
        }
        return self.set_baseline(user_id, baseline_data)

    def acknowledge_alert(
        self, session_id: str, alert_id: str, owner: str | None = None
    ) -> dict[str, Any]:
        session = self._require_session(session_id, owner)
        alert_manager = self._alert_managers.get(session_id)
        acknowledged = False
        if alert_manager is not None:
            acknowledged = alert_manager.acknowledge_alert(session.alerts, alert_id)
        return {"acknowledged": acknowledged}

    def _require_session(self, session_id: str, owner: str | None = None) -> MonitoringSession:
        """Resolve a session, enforcing ownership when a caller is supplied.

        ``owner=None`` is the unscoped internal path (direct/unit callers); when a
        caller *is* supplied it only ever resolves its own session, so a foreign id
        raises the same "Session not found" as a missing one — no cross-user read or
        write, and no existence oracle (both map to 404 at the route).
        """
        session = self.sessions.get(session_id)
        if session is None or (owner is not None and session.user_id != owner):
            raise ValueError(f"Session not found: {session_id}")
        return session

    def _normalise_sample(
        self,
        source: DataSource,
        sample_data: dict[str, Any],
        baseline: BaselineMetrics | None,
    ) -> BiometricSample:
        hrv_sdnn = self._optional_float(sample_data.get("hrv_sdnn"))
        hrv_rmssd = self._optional_float(sample_data.get("hrv_rmssd"))
        heart_rate = self._optional_float(sample_data.get("heart_rate"))
        stress_level = self._optional_float(sample_data.get("stress_level"))
        coherence = self._optional_float(sample_data.get("coherence"))
        respiratory_rate = self._optional_float(sample_data.get("respiratory_rate"))

        if hrv_rmssd is None and hrv_sdnn is not None:
            hrv_rmssd = round(hrv_sdnn * 0.8, 3)
        if hrv_sdnn is None and hrv_rmssd is not None:
            hrv_sdnn = round(hrv_rmssd / 0.8, 3)

        if stress_level is None:
            stress_level = self._derive_stress_level(baseline, hrv_sdnn, heart_rate)
        if coherence is None:
            coherence = self._derive_coherence(hrv_rmssd, respiratory_rate, stress_level)

        return BiometricSample(
            timestamp=_now(),
            source=source,
            hrv_sdnn=hrv_sdnn,
            hrv_rmssd=hrv_rmssd,
            heart_rate=heart_rate,
            stress_level=stress_level,
            coherence=coherence,
            respiratory_rate=respiratory_rate,
        )

    def _derive_stress_level(
        self,
        baseline: BaselineMetrics | None,
        hrv_sdnn: float | None,
        heart_rate: float | None,
    ) -> float | None:
        if hrv_sdnn is None and heart_rate is None:
            return None
        baseline_hr = baseline.avg_heart_rate if baseline is not None else 70.0
        baseline_hrv = baseline.avg_hrv_sdnn if baseline is not None else 50.0
        hr_component = 50.0
        hrv_component = 50.0
        if heart_rate is not None:
            hr_component = 50.0 + (heart_rate - baseline_hr) * 1.5
        if hrv_sdnn is not None and baseline_hrv > 0:
            hrv_component = 50.0 + (baseline_hrv - hrv_sdnn) * 1.2
        return round(max(0.0, min(100.0, (hr_component + hrv_component) / 2.0)), 3)

    def _derive_coherence(
        self,
        hrv_rmssd: float | None,
        respiratory_rate: float | None,
        stress_level: float | None,
    ) -> float | None:
        if hrv_rmssd is None and stress_level is None:
            return None
        hrv_component = 50.0 if hrv_rmssd is None else min(100.0, hrv_rmssd * 1.2)
        breathing_component = 75.0
        if respiratory_rate is not None:
            breathing_component = max(0.0, 100.0 - abs(respiratory_rate - 6.0) * 10.0)
        stress_component = 75.0 if stress_level is None else max(0.0, 100.0 - stress_level)
        return round((hrv_component + breathing_component + stress_component) / 3.0, 3)

    def _optional_float(self, value: Any) -> float | None:
        if value is None:
            return None
        return float(value)


_service: ContinuousMonitorCompatibilityService | None = None


def get_continuous_monitor_compat_service() -> ContinuousMonitorCompatibilityService:
    global _service
    if _service is None:
        _service = ContinuousMonitorCompatibilityService()
    return _service
