# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Test Intelligence Extended

from __future__ import annotations

import time

import numpy as np

from fluctara.intelligence.effectiveness import (
    BiometricBaseline,
    SessionMeasurements,
    score_session,
)
from fluctara.intelligence.monitor import (
    BiometricSample,
    ContinuousMonitor,
    TrendDirection,
    _classify_trend,
)
from fluctara.intelligence.optimizer import OptimizationGoal, ProtocolOptimizer


def _trend_for(metric: str, series: list[float]) -> TrendDirection:
    """Feed a single metric's series into a fresh monitor and read its trend."""
    mon = ContinuousMonitor()
    session = mon.start_session("u")
    now = time.time()
    for i, v in enumerate(series):
        mon.add_sample(
            session.session_id,
            BiometricSample(timestamp=now + i, source="test", **{metric: v}),
        )
    trends = {t.metric: t.direction for t in mon.get_trends(session.session_id)}
    return trends[metric]


# --- Effectiveness ---


def test_score_session_relaxation():
    baseline = BiometricBaseline(hrv_rmssd=30.0, stress_index=0.6)
    measurements = SessionMeasurements(
        hrv_rmssd_avg=45.0,
        stress_index_avg=0.3,
        coherence_ratio_avg=0.5,
        entrainment_ratio_avg=0.6,
        completion_pct=1.0,
    )
    result = score_session(baseline, measurements, "relaxation")
    assert 0 <= result.total <= 100
    assert result.level != ""


def test_score_session_focus():
    baseline = BiometricBaseline(hrv_rmssd=25.0, coherence_ratio=0.3)
    measurements = SessionMeasurements(
        hrv_rmssd_avg=30.0,
        coherence_ratio_avg=0.8,
        entrainment_ratio_avg=0.9,
        completion_pct=1.0,
    )
    result = score_session(baseline, measurements, "focus")
    assert result.total > 0


def test_score_session_defaults():
    result = score_session(BiometricBaseline(), SessionMeasurements())
    assert result.total >= 0


# --- Optimizer ---


def test_optimizer_suggest():
    opt = ProtocolOptimizer()
    result = opt.optimize("user1", OptimizationGoal.MAXIMIZE_ENTRAINMENT)
    assert "beat_frequency" in result.params
    assert "carrier_frequency" in result.params


def test_optimizer_record_and_improve():
    opt = ProtocolOptimizer()
    r1 = opt.optimize("user1", OptimizationGoal.MAXIMIZE_ENTRAINMENT)
    opt.record_outcome("user1", OptimizationGoal.MAXIMIZE_ENTRAINMENT, r1.params, 80.0)
    r2 = opt.optimize("user1", OptimizationGoal.MAXIMIZE_ENTRAINMENT)
    assert isinstance(r2.params, dict)


def test_optimizer_adapt_realtime():
    opt = ProtocolOptimizer()
    state = np.zeros(8)
    action = opt.adapt_realtime(state)
    assert isinstance(action, dict)


# --- Continuous Monitor ---


def test_monitor_lifecycle():
    mon = ContinuousMonitor()
    session = mon.start_session("user1")
    now = time.time()
    for i in range(10):
        sample = BiometricSample(
            timestamp=now + i,
            source="test",
            heart_rate=70.0 + i,
            hrv_sdnn=40.0,
            stress_level=30.0,
        )
        alerts = mon.add_sample(session.session_id, sample)
        assert isinstance(alerts, list)
    summary = mon.stop_session(session.session_id)
    assert isinstance(summary, dict)


def test_monitor_alerts_on_high_stress():
    mon = ContinuousMonitor()
    session = mon.start_session("user1")
    sample = BiometricSample(
        timestamp=time.time(),
        source="test",
        stress_level=90.0,
    )
    alerts = mon.add_sample(session.session_id, sample)
    assert any(a.metric == "stress_level" for a in alerts)


def test_monitor_trends():
    mon = ContinuousMonitor()
    session = mon.start_session("user1")
    now = time.time()
    for i in range(10):
        mon.add_sample(
            session.session_id,
            BiometricSample(
                timestamp=now + i,
                source="test",
                heart_rate=70.0 + i * 2,
                hrv_sdnn=50.0 - i,
            ),
        )
    trends = mon.get_trends(session.session_id)
    assert isinstance(trends, list)


def test_classify_trend_higher_is_better():
    # HRV / coherence: improving threshold above declining (5, -5).
    assert _classify_trend(10.0, 5.0, -5.0) is TrendDirection.IMPROVING
    assert _classify_trend(-10.0, 5.0, -5.0) is TrendDirection.DECLINING
    assert _classify_trend(0.0, 5.0, -5.0) is TrendDirection.STABLE
    # Boundaries are inclusive.
    assert _classify_trend(5.0, 5.0, -5.0) is TrendDirection.IMPROVING
    assert _classify_trend(-5.0, 5.0, -5.0) is TrendDirection.DECLINING


def test_classify_trend_lower_is_better():
    # Heart rate / stress: improving threshold below declining (-3, +3).
    # A drop is an improvement; a rise is a decline — the polarity must hold.
    assert _classify_trend(-10.0, -3.0, 3.0) is TrendDirection.IMPROVING
    assert _classify_trend(10.0, -3.0, 3.0) is TrendDirection.DECLINING
    assert _classify_trend(0.0, -3.0, 3.0) is TrendDirection.STABLE
    assert _classify_trend(-3.0, -3.0, 3.0) is TrendDirection.IMPROVING
    assert _classify_trend(3.0, -3.0, 3.0) is TrendDirection.DECLINING


def test_monitor_trends_heart_rate_polarity():
    # A sharply rising heart rate is physiologically worse → DECLINING,
    # a falling heart rate is better → IMPROVING. The pre-fix code inverted both.
    assert _trend_for("heart_rate", [60, 60, 60, 100, 100, 100]) is TrendDirection.DECLINING
    assert _trend_for("heart_rate", [100, 100, 100, 60, 60, 60]) is TrendDirection.IMPROVING


def test_monitor_trends_stress_polarity():
    assert _trend_for("stress_level", [30, 30, 30, 70, 70, 70]) is TrendDirection.DECLINING
    assert _trend_for("stress_level", [70, 70, 70, 30, 30, 30]) is TrendDirection.IMPROVING


def test_monitor_trends_hrv_and_coherence_higher_is_better():
    assert _trend_for("hrv_sdnn", [30, 30, 30, 55, 55, 55]) is TrendDirection.IMPROVING
    assert _trend_for("hrv_sdnn", [55, 55, 55, 30, 30, 30]) is TrendDirection.DECLINING
    assert _trend_for("coherence", [0.3, 0.3, 0.3, 0.6, 0.6, 0.6]) is TrendDirection.IMPROVING


def test_monitor_trends_stable_when_flat():
    assert _trend_for("heart_rate", [70, 70, 70, 70, 70, 70]) is TrendDirection.STABLE


def test_monitor_state():
    mon = ContinuousMonitor()
    session = mon.start_session("user1")
    mon.add_sample(
        session.session_id,
        BiometricSample(
            timestamp=time.time(),
            source="test",
            heart_rate=72.0,
        ),
    )
    state = mon.get_state(session.session_id)
    assert isinstance(state, dict)
    assert "sample_count" in state
