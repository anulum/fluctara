# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2027 Miroslav Šotek. All rights reserved.
# © Code 2020–2027 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Continuous Monitor Compatibility
"""Standalone-compatible continuous monitoring service.

Sessions, samples and baselines live in this process. So that one account cannot grow the
process without limit, a user holds at most ``MAX_ACTIVE_SESSIONS_PER_USER`` active sessions
and keeps at most ``MAX_RETAINED_SESSIONS_PER_USER`` sessions in all (the oldest completed
ones are forgotten first), and a session holds at most ``MAX_SAMPLES_PER_SESSION`` samples.
A request beyond a limit is refused with :class:`MonitorLimitError`; nothing is dropped
silently. A completed session accepts no further samples.

Means and standard deviations use the compiled engine's ``py_weighted_effectiveness_mean``
and ``py_std_dev`` when it is installed and exact Python ports of the same arithmetic
otherwise, so thresholds and trends do not depend on the backend.
"""

from __future__ import annotations

import importlib
import math
import threading
import uuid
from abc import ABC, abstractmethod
from collections.abc import Callable, Iterator, Sequence
from contextlib import contextmanager
from contextvars import ContextVar
from dataclasses import dataclass, field, replace
from datetime import UTC, datetime, timedelta
from enum import StrEnum
from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    from sqlalchemy.orm import Session

#: Most active sessions one user may run at once.
MAX_ACTIVE_SESSIONS_PER_USER = 3
#: Most sessions, active or completed, kept for one user.
MAX_RETAINED_SESSIONS_PER_USER = 20
#: Most samples one session holds: six hours at one sample a second.
MAX_SAMPLES_PER_SESSION = 21_600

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


class SessionNotFoundError(ValueError):
    """No session with this ID exists for the caller."""


class MonitorLimitError(ValueError):
    """A request would exceed a session or sample limit, or add to a completed session."""


class MonitorChoiceChanged(ValueError):
    """A delayed request predates the owner's current monitoring records."""


class DataSource(StrEnum):
    """Device or entry method a biometric sample came from."""

    APPLE_WATCH = "apple_watch"
    GARMIN = "garmin"
    WHOOP = "whoop"
    EEG = "eeg"
    MANUAL = "manual"


class MonitoringState(StrEnum):
    """Lifecycle state of a monitoring session."""

    IDLE = "idle"
    BASELINE = "baseline"
    ACTIVE = "active"
    PAUSED = "paused"
    COMPLETED = "completed"


class AlertLevel(StrEnum):
    """Severity of a monitoring alert."""

    INFO = "info"
    WARNING = "warning"
    CRITICAL = "critical"


class TrendDirection(StrEnum):
    """Whether a metric moved towards or away from its healthy direction."""

    IMPROVING = "improving"
    STABLE = "stable"
    DECLINING = "declining"


def _now() -> datetime:
    """Return the current UTC time."""
    return datetime.now(UTC)


def _iso(value: datetime) -> str:
    """Return ``value`` as an ISO 8601 UTC string."""
    return value.astimezone(UTC).isoformat()


def _engine_function(name: str) -> Any | None:
    """Return the compiled engine's function ``name``, or ``None`` without the engine."""
    try:
        engine = importlib.import_module("fluctara_engine")
    except ImportError:
        return None
    return getattr(engine, name, None)


def _mean(values: list[float]) -> float:
    """Return the arithmetic mean, 0 for no values, as the engine computes it.

    The Python form adds left to right, like the engine; ``sum`` compensates rounding and
    would give a different result for values that cancel.
    """
    if not values:
        return 0.0
    engine_mean = _engine_function("py_weighted_effectiveness_mean")
    if engine_mean is not None:
        return float(engine_mean(values, [1.0] * len(values)))
    total = 0.0
    for value in values:
        total += value
    return total / float(len(values))


def _std(values: list[float]) -> float:
    """Return the population standard deviation, 0 below two values, as the engine computes it."""
    if len(values) < 2:
        return 0.0
    engine_std = _engine_function("py_std_dev")
    if engine_std is not None:
        return float(engine_std(values))
    count = float(len(values))
    total = 0.0
    squares = 0.0
    for value in values:
        total += value
        squares += value * value
    return math.sqrt(max(0.0, (squares - (total * total) / count) / count))


@dataclass
class BiometricSample:
    """One biometric reading, with values derived where the source gave none."""

    timestamp: datetime
    source: DataSource
    hrv_sdnn: float | None = None
    hrv_rmssd: float | None = None
    heart_rate: float | None = None
    stress_level: float | None = None
    coherence: float | None = None
    respiratory_rate: float | None = None

    def to_dict(self) -> dict[str, Any]:
        """Return the sample as JSON-compatible values."""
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
    """A user's resting reference values that personalise alert thresholds."""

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
        """Return the baseline as JSON-compatible values."""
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
    """A threshold crossing raised for one sample."""

    alert_id: str
    timestamp: datetime
    level: AlertLevel
    metric: str
    value: float
    threshold: float
    message: str
    acknowledged: bool = False

    def to_dict(self) -> dict[str, Any]:
        """Return the alert as JSON-compatible values."""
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
    """Direction and size of a metric's change over recent samples."""

    metric: str
    direction: TrendDirection
    change_percent: float
    start_value: float
    current_value: float
    window_minutes: int
    significance: str

    def to_dict(self) -> dict[str, Any]:
        """Return the trend as JSON-compatible values."""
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
    """One monitoring session with its samples, alerts and summary."""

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
        """Return the session's public state as JSON-compatible values."""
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
    """Compare the first and last few samples of a metric."""

    def __init__(self, window_minutes: int = 5) -> None:
        """Label trends with a nominal window of ``window_minutes``."""
        self.window_minutes = window_minutes

    def analyze_hrv_trend(
        self, samples: list[BiometricSample], baseline: BaselineMetrics | None = None
    ) -> TrendAnalysis:
        """Return the SDNN trend; a rise of more than 5 % is improving."""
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
        """Return the heart-rate trend; a fall of more than 3 % is improving."""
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
        """Return the stress trend; a fall of more than 5 % is improving."""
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
        """Compare the means of the first and last three values against the thresholds in %."""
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
    """Raise alerts for samples against default or baseline-derived thresholds."""

    def __init__(
        self,
        thresholds: dict[str, float] | None = None,
        baseline: BaselineMetrics | None = None,
    ) -> None:
        """Start from ``thresholds`` or the defaults, personalised by ``baseline`` if given."""
        self.thresholds = dict(DEFAULT_THRESHOLDS if thresholds is None else thresholds)
        self.baseline = baseline
        if baseline is not None:
            self.update_baseline(baseline)

    def update_baseline(self, baseline: BaselineMetrics) -> None:
        """Derive thresholds from ``baseline``: HRV floors 10/5 ms, heart rate at least default."""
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
        """Return the alerts ``sample`` raises, at most one per metric."""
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
        """Mark the alert ``alert_id`` acknowledged; return whether it was found."""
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
        """Create an alert stamped now with a short random ID."""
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
    """Combine recent samples into one reading weighted by source reliability."""

    def __init__(self) -> None:
        """Weight wearables fully, EEG at 0.8 and manual entries at 0.5."""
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
        """Return the weighted mean of the last ``window_seconds`` of samples or the last five."""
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
        """Return the source-weighted mean of one field, or ``None`` when no sample has it."""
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
    """Summarise a completed session and rate its effectiveness."""

    def generate(
        self,
        session: MonitoringSession,
        trend_analyzer: TrendAnalyzer,
    ) -> dict[str, Any]:
        """Return duration, per-metric statistics and trends, alert counts and effectiveness."""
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
        """Score effectiveness from 50 by the three trend directions and rate the score."""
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


class MonitorSessions(ABC):
    """Coordinate account-scoped reads, deferred changes and erasure for both monitors.

    This module also runs as a standalone monitor. It knows the sequence of the
    last withdrawal, while the HTTP boundary owns the decision to use a reading.
    """

    def __init__(self) -> None:
        """Bound lock storage and keep a request's changes private until accepted."""
        self._locks = tuple(threading.RLock() for _ in range(64))
        self._withdrawals: dict[str, int] = {}
        self._pending: ContextVar[list[Callable[[], None]] | None] = ContextVar(
            "monitor_changes", default=None
        )

    def _owner_lock(self, owner: str) -> threading.RLock:
        """Use the same bounded set of locks for access and erasure."""
        return self._locks[hash(owner) % len(self._locks)]

    @contextmanager
    def account(self, owner: str, last_denial: int | None) -> Iterator[None]:
        """Keep retained sessions and baselines within one uninterrupted period of consent.

        A withdrawal on a different process can leave this service holding old data.
        Refreshing a grant without a withdrawal leaves the journal's last denial unchanged.
        A delayed operation cannot remove or edit the new account state.
        Prepare one operation per request. Apply its changes only after the caller's
        final permission check. A refusal leaves the existing readings unchanged.
        """
        with self._owner_lock(owner):
            previous = self._withdrawals.get(owner)
            if previous != last_denial:
                if previous is not None and (last_denial is None or previous > last_denial):
                    raise MonitorChoiceChanged
                self.forget(owner)
            pending: list[Callable[[], None]] = []
            previous_context = self._pending.set(pending)
            try:
                yield
            finally:
                self._pending.reset(previous_context)
            for apply in pending:
                apply()
            if last_denial is not None and previous != last_denial and self.has_readings(owner):
                self._withdrawals[owner] = last_denial

    def _write(self, apply: Callable[[], None]) -> None:
        """Keep direct Python calls immediate. A request waits for its final consent check."""
        pending = self._pending.get()
        if pending is None:
            apply()
        else:
            pending.append(apply)

    @abstractmethod
    def has_readings(self, owner: str) -> bool:
        """Whether this monitor holds a session or baseline for the account."""

    @abstractmethod
    def _clear(self, owner: str) -> int:
        """Remove the owner's retained records under the account lock."""

    def forget(self, user_id: str) -> int:
        """Drop this account's retained records and its prior decision, returning the count."""
        with self._owner_lock(user_id):
            removed = self._clear(user_id)
            self._withdrawals.pop(user_id, None)
            return removed


class ContinuousMonitorCompatibilityService(MonitorSessions):
    """In-process continuous monitoring sessions, baselines and alerts."""

    def __init__(self) -> None:
        """Start with no sessions or baselines."""
        super().__init__()
        self.sessions: dict[str, MonitoringSession] = {}
        self.baselines: dict[str, BaselineMetrics] = {}
        self.trend_analyzer = TrendAnalyzer()
        self.aggregator = DataAggregator()
        self.summary_generator = SessionSummaryGenerator()
        self._alert_managers: dict[str, AlertManager] = {}

    def has_readings(self, owner: str) -> bool:
        """Whether a session or a baseline is still retained for this account."""
        return owner in self.baselines or any(
            session.user_id == owner for session in tuple(self.sessions.values())
        )

    def status(self, *, owner: str | None = None) -> dict[str, Any]:
        """Return one account's counts and the service features.

        The HTTP route supplies the authenticated owner. Direct Python callers
        can omit the owner for the existing process-wide summary.
        """
        active = total = 0
        for session in tuple(self.sessions.values()):
            if owner is not None and session.user_id != owner:
                continue
            total += 1
            if session.state is MonitoringState.ACTIVE:
                active += 1
        return {
            "service": "continuous_monitor",
            "version": "1.0.0",
            "active_sessions": active,
            "total_sessions": total,
            "baselines_stored": len(self.baselines)
            if owner is None
            else int(owner in self.baselines),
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
        sources: Sequence[str],
        ccw_session_id: str | None = None,
    ) -> dict[str, Any]:
        """Start an active session for ``user_id`` from ``sources``.

        Parameters
        ----------
        user_id : str
            Account identifier used to scope the operation.
        sources : Sequence[str]
            Input streams to attach to the session.
        ccw_session_id : str | None
            Session identifier linking this run to CCW.

        Returns
        -------
        dict[str, Any]
            Session details for the selected input sources.

        Raises
        ------
        MonitorLimitError
            The user already runs ``MAX_ACTIVE_SESSIONS_PER_USER`` active sessions.

        Notes
        -----
        ``ValueError`` — A source is unknown.
        """
        data_sources = [DataSource(source) for source in sources]
        own = [item for item in tuple(self.sessions.values()) if item.user_id == user_id]
        if (
            sum(item.state is MonitoringState.ACTIVE for item in own)
            >= MAX_ACTIVE_SESSIONS_PER_USER
        ):
            raise MonitorLimitError(
                f"at most {MAX_ACTIVE_SESSIONS_PER_USER} monitoring sessions may be active at once"
            )
        completed = [item for item in own if item.state is not MonitoringState.ACTIVE]
        evict = sorted(completed, key=lambda item: item.start_time)[
            : max(0, len(own) + 1 - MAX_RETAINED_SESSIONS_PER_USER)
        ]
        session = MonitoringSession(
            session_id=uuid.uuid4().hex,
            user_id=user_id,
            ccw_session_id=ccw_session_id,
            start_time=_now(),
            state=MonitoringState.ACTIVE,
            sources=data_sources,
            baseline=self.baselines.get(user_id),
        )

        def save_session() -> None:
            for stale in evict:
                del self.sessions[stale.session_id]
            self.sessions[session.session_id] = session
            self._alert_managers[session.session_id] = AlertManager(baseline=session.baseline)

        self._write(save_session)
        return session.to_dict()

    def add_sample(
        self, session_id: str, sample_data: dict[str, Any], owner: str | None = None
    ) -> dict[str, Any]:
        """Add one sample to an active session and return the alerts it raised.

        Parameters
        ----------
        session_id : str
            Session to which the operation belongs.
        sample_data : dict[str, Any]
            Fields of the incoming observation.
        owner : str | None
            Account whose records may be accessed.

        Returns
        -------
        dict[str, Any]
            Alerts raised by the new sample.

        Raises
        ------
        MonitorLimitError
            The session is completed or already holds ``MAX_SAMPLES_PER_SESSION`` samples.

        Notes
        -----
        ``ValueError`` — The session is not found for ``owner``, or the source is
        unknown.
        """
        session = self._require_session(session_id, owner)
        if session.state is not MonitoringState.ACTIVE:
            raise MonitorLimitError("a completed monitoring session accepts no samples")
        if len(session.samples) >= MAX_SAMPLES_PER_SESSION:
            raise MonitorLimitError(
                f"a monitoring session holds at most {MAX_SAMPLES_PER_SESSION} samples"
            )
        source = DataSource(sample_data.get("source", DataSource.MANUAL.value))
        sample = self._normalise_sample(source, sample_data, session.baseline)
        alert_manager = self._alert_managers[session_id]
        alerts = alert_manager.check_sample(sample)

        def save_sample() -> None:
            session.samples.append(sample)
            session.alerts.extend(alerts)

        count = len(session.samples) + 1
        self._write(save_sample)
        return {
            "sample_added": True,
            "sample_count": count,
            "alerts": [alert.to_dict() for alert in alerts],
        }

    def get_session_state(self, session_id: str, owner: str | None = None) -> dict[str, Any]:
        """Return the session with its current weighted metrics, trends and last five alerts."""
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
        """Complete the session and summarise it; stopping a completed session changes nothing."""
        session = self._require_session(session_id, owner)
        if session.state is MonitoringState.COMPLETED:
            return session.to_dict()
        completed = replace(session, end_time=_now(), state=MonitoringState.COMPLETED)
        completed.summary = self.summary_generator.generate(completed, self.trend_analyzer)

        def complete() -> None:
            session.end_time = completed.end_time
            session.state = completed.state
            session.summary = completed.summary
            self._alert_managers.pop(session_id, None)

        self._write(complete)
        return completed.to_dict()

    def set_baseline(self, user_id: str, baseline_data: dict[str, Any]) -> dict[str, Any]:
        """Store the user's baseline and apply it to their sessions' alert thresholds."""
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

        def save_baseline() -> None:
            self.baselines[user_id] = baseline
            for session in tuple(self.sessions.values()):
                if session.user_id != user_id:
                    continue
                session.baseline = baseline
                manager = self._alert_managers.get(session.session_id)
                if manager is not None:
                    manager.update_baseline(baseline)

        self._write(save_baseline)
        return baseline.to_dict()

    def get_baseline(self, user_id: str) -> dict[str, Any]:
        """Return the user's baseline, or an invalid marker when none is set."""
        baseline = self.baselines.get(user_id)
        if baseline is None:
            return {"valid": False, "message": "No baseline set"}
        return baseline.to_dict()

    def _clear(self, owner: str) -> int:
        """Drop this account's sessions, samples, alerts and baseline."""
        owned = [sid for sid, session in tuple(self.sessions.items()) if session.user_id == owner]
        for sid in owned:
            del self.sessions[sid]
            self._alert_managers.pop(sid, None)
        had_baseline = self.baselines.pop(owner, None) is not None
        return len(owned) + int(had_baseline)

    def calculate_baseline_from_history(
        self,
        user_id: str,
        samples: list[dict[str, Any]],
    ) -> dict[str, Any]:
        """Set the user's baseline from historical samples, with defaults for missing metrics."""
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
        """Acknowledge an alert of the session, also after the session is completed."""
        session = self._require_session(session_id, owner)
        alert = next((item for item in session.alerts if item.alert_id == alert_id), None)
        if alert is None:
            return {"acknowledged": False}

        def acknowledge() -> None:
            alert.acknowledged = True

        self._write(acknowledge)
        return {"acknowledged": True}

    def _require_session(self, session_id: str, owner: str | None = None) -> MonitoringSession:
        """Resolve a session, enforcing ownership when a caller is supplied.

        ``owner=None`` is the unscoped internal path (direct/unit callers); when a
        caller *is* supplied it only ever resolves its own session, so a foreign id
        raises the same "Session not found" as a missing one — no cross-user read or
        write, and no existence oracle (both map to 404 at the route).
        """
        session = self.sessions.get(session_id)
        if session is None or (owner is not None and session.user_id != owner):
            raise SessionNotFoundError(f"Session not found: {session_id}")
        return session

    def _normalise_sample(
        self,
        source: DataSource,
        sample_data: dict[str, Any],
        baseline: BaselineMetrics | None,
    ) -> BiometricSample:
        """Build a sample, deriving RMSSD or SDNN from the other and absent stress or coherence."""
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
        """Estimate stress 0–100 from heart rate and SDNN relative to the baseline or defaults."""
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
        """Estimate coherence 0–100 from RMSSD, breathing near six per minute and low stress."""
        if hrv_rmssd is None and stress_level is None:
            return None
        hrv_component = 50.0 if hrv_rmssd is None else min(100.0, hrv_rmssd * 1.2)
        breathing_component = 75.0
        if respiratory_rate is not None:
            breathing_component = max(0.0, 100.0 - abs(respiratory_rate - 6.0) * 10.0)
        stress_component = 75.0 if stress_level is None else max(0.0, 100.0 - stress_level)
        return round((hrv_component + breathing_component + stress_component) / 3.0, 3)

    def _optional_float(self, value: Any) -> float | None:
        """Return ``value`` as a float, keeping ``None``."""
        if value is None:
            return None
        return float(value)


_service: ContinuousMonitorCompatibilityService | None = None
_service_lock = threading.Lock()


def get_continuous_monitor_compat_service() -> ContinuousMonitorCompatibilityService:
    """Return the process-wide monitoring service, creating it on first use."""
    global _service
    with _service_lock:
        if _service is None:
            _service = ContinuousMonitorCompatibilityService()
        return _service


def forget_monitor_readings(user_id: str, db: Session) -> int:
    """Drop what the monitoring service holds from ``user_id``; returns how many items went.

    The sessions, samples and baselines live in process memory, so ``db`` is not needed, and
    the service is not created when it was never used.
    """
    del db
    if _service is None:
        return 0
    return _service.forget(user_id)
