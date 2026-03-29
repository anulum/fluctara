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
from fluctara.intelligence.monitor import BiometricSample, ContinuousMonitor
from fluctara.intelligence.optimizer import OptimizationGoal, ProtocolOptimizer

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
