# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Continuous monitor service tests
"""Trends, alerts, summaries, limits and backend parity of the continuous monitor service."""

from __future__ import annotations

import importlib.util
import json
import subprocess
import sys
from datetime import timedelta
from types import FrameType
from typing import Any

import pytest

from fluctara.intelligence import continuous_monitor_compat as monitor
from fluctara.intelligence.continuous_monitor_compat import (
    AlertLevel,
    AlertManager,
    BaselineMetrics,
    BiometricSample,
    ContinuousMonitorCompatibilityService,
    DataAggregator,
    DataSource,
    MonitoringSession,
    MonitoringState,
    MonitorLimitError,
    SessionSummaryGenerator,
    TrendAnalyzer,
    TrendDirection,
)

#: Values that cancel: added left to right, the 1.0 is lost against 1e16 and the mean is 0.
CANCELLING = [0.1] * 10 + [1e16, 1.0, -1e16]
CLOSE = [100.0 + index * 0.01 for index in range(7)]


def _sample(**values: Any) -> BiometricSample:
    """A manual sample taken now with ``values``."""
    return BiometricSample(timestamp=monitor._now(), source=DataSource.MANUAL, **values)


def _baseline(**values: Any) -> BaselineMetrics:
    """A baseline with ordinary resting values, overridden by ``values``."""
    fields: dict[str, Any] = {
        "user_id": "user",
        "avg_hrv_sdnn": 50.0,
        "avg_hrv_rmssd": 40.0,
        "avg_heart_rate": 70.0,
        "avg_stress": 35.0,
        "hrv_std": 15.0,
        "hr_std": 10.0,
        "sample_count": 3,
    }
    return BaselineMetrics(**{**fields, **values})


def test_python_statistics_and_fresh_service_without_site_packages() -> None:
    """A clean interpreter runs the real module without any optional extension."""
    program = """
import json, runpy, sys

module = runpy.run_path(sys.argv[1])
cancelling, close = json.load(sys.stdin)
service = module["get_continuous_monitor_compat_service"]
initial = service()
print(json.dumps([
    module["_engine_function"]("py_std_dev") is None,
    module["_mean"](cancelling), module["_std"](close),
    initial is service(), initial.status()["active_sessions"],
]))
"""
    result = subprocess.run(
        [sys.executable, "-I", "-S", "-c", program, monitor.__file__],
        input=json.dumps([CANCELLING, CLOSE]),
        text=True,
        capture_output=True,
        check=True,
        timeout=300,
    )
    assert json.loads(result.stdout) == [True, 0.0, 0.019999999955263255, True, 0]


def test_python_statistics_without_the_engine_in_this_process(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The same fallback in the measured process, as an installation without the engine runs it.

    The clean-interpreter test above runs outside coverage measurement. Here the optional
    extension is absent for the import system, as it is when it was never installed.
    """
    monkeypatch.setitem(sys.modules, "fluctara_engine", None)
    assert monitor._engine_function("py_std_dev") is None
    assert monitor._mean(CANCELLING) == 0.0
    assert monitor._std(CLOSE) == 0.019999999955263255


def test_statistics_match_the_engine_arithmetic() -> None:
    """Both installations preserve left-to-right accumulation and cancellation."""
    assert monitor._mean(CANCELLING) == 0.0
    assert monitor._std(CLOSE) == 0.019999999955263255
    assert monitor._mean([]) == 0.0
    assert monitor._std([4.0]) == 0.0
    assert monitor._engine_function("py_missing") is None


def test_baseline_uses_the_installed_statistics_backend() -> None:
    """Observe real extension calls during public baseline calculation when installed."""
    samples = [{"hrv_sdnn": v} for v in CANCELLING] + [{"heart_rate": v} for v in CLOSE]
    service = ContinuousMonitorCompatibilityService()
    if importlib.util.find_spec("fluctara_engine") is None:
        assert monitor._engine_function("py_std_dev") is None
        baseline = service.calculate_baseline_from_history("user", samples)
    else:
        import fluctara_engine

        mean = fluctara_engine.py_weighted_effectiveness_mean
        std = fluctara_engine.py_std_dev
        assert monitor._engine_function("py_std_dev") is std
        calls: list[object] = []

        def observe(frame: FrameType, event: str, arg: object) -> None:
            """Record native calls without replacing either implementation."""
            if event == "c_call" and (arg is mean or arg is std):
                calls.append(arg)

        previous = sys.getprofile()
        sys.setprofile(observe)
        try:
            baseline = service.calculate_baseline_from_history("user", samples)
        finally:
            sys.setprofile(previous)
        assert mean in calls and std in calls
    assert baseline["avg_hrv_sdnn"] == 0.0
    assert baseline["hr_std"] == 0.02


@pytest.mark.parametrize(
    ("values", "direction", "significance"),
    [
        ([50.0, 50.0, 50.0, 50.0, 50.0, 50.0], TrendDirection.STABLE, "minimal"),
        ([50.0, 50.0, 50.0, 44.0, 44.0, 44.0], TrendDirection.DECLINING, "moderate"),
        ([50.0, 50.0, 50.0, 70.0, 70.0, 70.0], TrendDirection.IMPROVING, "significant"),
    ],
)
def test_hrv_trends_improve_upwards(
    values: list[float], direction: TrendDirection, significance: str
) -> None:
    """A higher SDNN improves; changes within 5 % are stable."""
    trend = TrendAnalyzer().analyze_hrv_trend([_sample(hrv_sdnn=value) for value in values])
    assert (trend.direction, trend.significance) == (direction, significance)


@pytest.mark.parametrize(
    ("values", "direction"),
    [
        ([70.0, 70.0, 70.0, 80.0, 80.0, 80.0], TrendDirection.DECLINING),
        ([70.0, 70.0, 70.0, 71.0, 71.0, 71.0], TrendDirection.STABLE),
        ([70.0, 70.0, 70.0, 60.0, 60.0, 60.0], TrendDirection.IMPROVING),
    ],
)
def test_heart_rate_trends_improve_downwards(
    values: list[float], direction: TrendDirection
) -> None:
    """A lower heart rate improves; a rise of more than 3 % declines."""
    trend = TrendAnalyzer().analyze_hr_trend([_sample(heart_rate=value) for value in values])
    assert trend.direction is direction


def test_a_trend_needs_two_values_and_a_positive_start() -> None:
    """One value is stable at that value; a zero start reports no change."""
    single = TrendAnalyzer().analyze_stress_trend([_sample(stress_level=40.0)])
    assert (single.direction, single.start_value, single.change_percent) == (
        TrendDirection.STABLE,
        40.0,
        0.0,
    )
    empty = TrendAnalyzer().analyze_stress_trend([])
    assert empty.current_value == 0.0
    zero = TrendAnalyzer().analyze_stress_trend([_sample(stress_level=0.0)] * 2)
    assert zero.change_percent == 0.0


def test_alerts_cover_every_threshold() -> None:
    """Each metric raises its warning or critical alert; normal values raise none."""
    manager = AlertManager()
    levels = {
        (alert.metric, alert.level)
        for values in (
            {"hrv_sdnn": 15.0, "heart_rate": 110.0, "stress_level": 75.0},
            {"hrv_sdnn": 5.0, "heart_rate": 130.0, "stress_level": 90.0},
            {"heart_rate": 42.0},
            {"heart_rate": 35.0},
        )
        for alert in manager.check_sample(_sample(**values))
    }
    assert levels == {
        ("hrv_sdnn", AlertLevel.WARNING),
        ("hrv_sdnn", AlertLevel.CRITICAL),
        ("heart_rate", AlertLevel.WARNING),
        ("heart_rate", AlertLevel.CRITICAL),
        ("stress_level", AlertLevel.WARNING),
        ("stress_level", AlertLevel.CRITICAL),
    }
    assert manager.check_sample(_sample(hrv_sdnn=60.0, heart_rate=70.0, stress_level=30.0)) == []
    assert manager.check_sample(_sample()) == []


def test_a_baseline_personalises_thresholds_within_their_floors() -> None:
    """HRV thresholds follow the baseline down to 10 and 5 ms; heart rate never below defaults."""
    manager = AlertManager(baseline=_baseline(avg_hrv_sdnn=12.0, hrv_std=10.0, hr_std=1.0))
    assert manager.thresholds["hrv_low_warning"] == 10.0
    assert manager.thresholds["hrv_low_critical"] == 5.0
    assert manager.thresholds["hr_high_warning"] == 100.0
    alerts = [manager._create_alert(AlertLevel.INFO, "x", 1.0, 2.0, "info")]
    assert not manager.acknowledge_alert(alerts, "other")
    assert manager.acknowledge_alert(alerts, alerts[0].alert_id) and alerts[0].acknowledged


def test_aggregation_weights_sources_and_falls_back_to_the_last_five() -> None:
    """Recent samples are weighted by source; old ones fall back to the last five."""
    aggregator = DataAggregator()
    assert aggregator.aggregate_samples([]).source is DataSource.MANUAL
    old = [
        BiometricSample(
            timestamp=monitor._now() - timedelta(hours=1),
            source=DataSource.GARMIN,
            heart_rate=float(60 + index),
        )
        for index in range(7)
    ]
    aggregated = aggregator.aggregate_samples(old)
    assert aggregated.heart_rate == 64.0 and aggregated.source is DataSource.GARMIN
    assert aggregated.hrv_sdnn is None


def test_summaries_report_each_metric_present_and_rate_effectiveness() -> None:
    """Missing metrics are omitted; declining trends lower the score and rating."""
    generator = SessionSummaryGenerator()
    session = MonitoringSession(
        session_id="s",
        user_id="user",
        ccw_session_id=None,
        start_time=monitor._now(),
        state=MonitoringState.ACTIVE,
        sources=[DataSource.MANUAL],
    )
    assert generator.generate(session, TrendAnalyzer()) == {
        "valid": False,
        "message": "No data collected",
    }
    session.samples = [_sample(heart_rate=value) for value in (60.0, 60.0, 60.0, 90.0, 90.0, 90.0)]
    summary = generator.generate(session, TrendAnalyzer())
    assert "hrv" not in summary and "stress" not in summary and "heart_rate" in summary
    assert summary["effectiveness"] == {
        "score": 40,
        "rating": "moderate",
        "factors": ["Heart rate increased"],
    }
    declining = [
        _sample(hrv_sdnn=h, stress_level=s)
        for h, s in (
            (60.0, 20.0),
            (60.0, 20.0),
            (60.0, 20.0),
            (30.0, 60.0),
            (30.0, 60.0),
            (30.0, 60.0),
        )
    ]
    session.samples = declining
    rated = generator.generate(session, TrendAnalyzer())["effectiveness"]
    assert rated == {
        "score": 25,
        "rating": "limited",
        "factors": ["HRV declined", "Stress increased"],
    }


def test_sessions_are_limited_per_user_and_completed_ones_are_retired() -> None:
    """Only the oldest completed session of the owner is evicted at capacity."""
    service = ContinuousMonitorCompatibilityService()
    active = [service.start_session("user", ["manual"])["session_id"] for _ in range(3)]
    other = service.start_session("other", ["eeg"])["session_id"]
    with pytest.raises(MonitorLimitError, match="at most 3 monitoring sessions"):
        service.start_session("user", ["manual"])
    for session_id in active:
        service.stop_session(session_id)
    retained = active.copy()
    while len(retained) < monitor.MAX_RETAINED_SESSIONS_PER_USER:
        session_id = service.start_session("user", ["garmin"])["session_id"]
        service.stop_session(session_id)
        retained.append(session_id)
    assert set(service.sessions) == {other, *retained}
    newest = service.start_session("user", ["garmin"])["session_id"]
    assert set(service.sessions) == {other, newest, *retained[1:]}


def test_samples_are_limited_and_completed_sessions_accept_none() -> None:
    """A full or completed session refuses samples. Stopping again changes nothing."""
    limit = monitor.MAX_SAMPLES_PER_SESSION
    service = ContinuousMonitorCompatibilityService()
    session_id = service.start_session("user", ["manual"])["session_id"]
    for _ in range(limit - 1):
        service.add_sample(session_id, {"heart_rate": 70.0})
    last = service.add_sample(session_id, {"heart_rate": 200.0})
    assert last["sample_count"] == limit
    alert = last["alerts"][0]
    with pytest.raises(MonitorLimitError, match=f"at most {limit} samples"):
        service.add_sample(session_id, {"heart_rate": 70.0})
    first = service.stop_session(session_id)
    assert first["summary"]["effectiveness"] == {
        "score": 25,
        "rating": "limited",
        "factors": ["Heart rate increased", "Stress increased"],
    }
    assert service.stop_session(session_id) == first
    with pytest.raises(MonitorLimitError, match="completed monitoring session accepts no samples"):
        service.add_sample(session_id, {"heart_rate": 70.0})
    assert len(service.sessions[session_id].samples) == limit
    assert service.acknowledge_alert(session_id, alert["alert_id"]) == {"acknowledged": True}
    assert service.acknowledge_alert(session_id, "missing") == {"acknowledged": False}
    with pytest.raises(ValueError, match="Session not found"):
        service.acknowledge_alert(session_id, alert["alert_id"], owner="intruder")


def test_baselines_update_running_sessions_and_default_missing_history() -> None:
    """A new baseline reaches the user's active sessions; history without values uses defaults."""
    service = ContinuousMonitorCompatibilityService()
    assert service.get_baseline("user") == {"valid": False, "message": "No baseline set"}
    running = service.start_session("user", ["manual"])["session_id"]
    finished = service.start_session("user", ["manual"])["session_id"]
    service.stop_session(finished)
    service.start_session("other", ["manual"])
    service.set_baseline("user", {"avg_heart_rate": 100.0, "hr_std": 10.0})
    assert service._alert_managers[running].thresholds["hr_high_warning"] == 120.0
    assert service.sessions[finished].baseline is not None
    defaults = service.calculate_baseline_from_history("user", [{"heart_rate": 60.0}, {}])
    assert (defaults["avg_hrv_sdnn"], defaults["hrv_std"], defaults["avg_stress"]) == (
        50.0,
        15.0,
        35.0,
    )
    assert (defaults["avg_heart_rate"], defaults["hr_std"], defaults["sample_count"]) == (
        60.0,
        10.0,
        2,
    )
    assert service.get_baseline("user")["avg_heart_rate"] == 60.0


def test_absent_values_are_derived_from_the_others() -> None:
    """SDNN follows RMSSD, stress follows heart rate or HRV, coherence follows breathing."""
    service = ContinuousMonitorCompatibilityService()
    from_rmssd = service._normalise_sample(DataSource.MANUAL, {"hrv_rmssd": 40.0}, None)
    assert from_rmssd.hrv_sdnn == 50.0 and from_rmssd.stress_level == 50.0
    heart_only = service._normalise_sample(DataSource.MANUAL, {"heart_rate": 90.0}, None)
    assert heart_only.stress_level == 65.0 and heart_only.hrv_rmssd is None
    assert heart_only.coherence == round((50.0 + 75.0 + 35.0) / 3.0, 3)
    flat = service._normalise_sample(
        DataSource.MANUAL,
        {"hrv_sdnn": 30.0, "respiratory_rate": 12.0},
        _baseline(avg_hrv_sdnn=0.0),
    )
    assert flat.stress_level == 50.0
    assert flat.coherence == round((min(100.0, 24.0 * 1.2) + 40.0 + 50.0) / 3.0, 3)
    nothing = service._normalise_sample(DataSource.MANUAL, {}, None)
    assert (nothing.stress_level, nothing.coherence) == (None, None)


def test_completed_session_reports_improvement_in_all_three_metrics() -> None:
    """The account sees the latest readings and an excellent final score."""
    service = ContinuousMonitorCompatibilityService()
    session = service.start_session("user", ["manual"])["session_id"]
    for hrv, heart_rate, stress in [(30.0, 95.0, 60.0)] * 3 + [(60.0, 65.0, 20.0)] * 3:
        service.add_sample(
            session,
            {
                "hrv_sdnn": hrv,
                "heart_rate": heart_rate,
                "stress_level": stress,
                "coherence": 70.0,
            },
        )
    state = service.get_session_state(session, owner="user")
    assert state["session"]["sample_count"] == 6
    assert state["current_metrics"]["heart_rate"] == pytest.approx(80.0)
    assert service.status()["active_sessions"] == 1
    completed = service.stop_session(session, owner="user")
    assert completed["summary"]["effectiveness"] == {
        "score": 100,
        "rating": "excellent",
        "factors": ["HRV improved", "Heart rate decreased", "Stress reduced"],
    }
    assert service.status()["active_sessions"] == 0


def test_constant_readings_keep_the_neutral_score() -> None:
    """A stable session earns no trend bonuses or penalties."""
    service = ContinuousMonitorCompatibilityService()
    session = service.start_session("user", ["manual"])["session_id"]
    for _ in range(6):
        service.add_sample(session, {"heart_rate": 70.0})
    assert service.stop_session(session)["summary"]["effectiveness"] == {
        "score": 50,
        "rating": "good",
        "factors": [],
    }
