# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Test Continuous Monitor
"""Tests for the continuous biometric monitor.

Covers the session lifecycle (start/stop), threshold alerting across the
warning and critical bands and the inactive-session and callback paths,
alert acknowledgement, trend detection with the six-sample guard, the
``_classify_trend`` polarity table (higher-is-better vs lower-is-better with
inclusive boundaries) and its physiological consequences for heart rate and
stress, per-session owner scoping on every by-id accessor, and the Rust
delegation contract for the trend computation — the pure-Python path runs
because ``fluctara_engine`` ships no ``py_trend_metrics`` in this build.

Consolidated from the dissolved test_intelligence_batch2.py and
test_intelligence_extended.py buckets — this is the dedicated per-module test
surface for ``intelligence/monitor.py`` (neither bucket was a dedicated file).
"""

from __future__ import annotations

import time

import pytest

import fluctara.intelligence.monitor as mon_mod
from fluctara.intelligence.monitor import (
    AlertLevel,
    BiometricSample,
    ContinuousMonitor,
    TrendDirection,
    _classify_trend,
)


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


def _sixpack(mon: ContinuousMonitor, sid: str, *, user_id: str | None = None) -> None:
    now = time.time()
    for i in range(6):
        mon.add_sample(
            sid,
            BiometricSample(
                timestamp=now + i, source="t", hrv_sdnn=40.0 + i * 2, heart_rate=70.0 - i
            ),
            user_id=user_id,
        )


class TestMonitorLifecycle:
    def test_start_session(self) -> None:
        mon = ContinuousMonitor()
        session = mon.start_session("user1")
        assert session.session_id
        assert session.user_id == "user1"
        assert session.is_active

    def test_stop_session_empty(self) -> None:
        mon = ContinuousMonitor()
        session = mon.start_session("u1")
        result = mon.stop_session(session.session_id)
        assert result["total_samples"] == 0
        assert "duration_s" in result

    def test_stop_session_after_samples(self) -> None:
        mon = ContinuousMonitor()
        session = mon.start_session("user1")
        now = time.time()
        for i in range(10):
            mon.add_sample(
                session.session_id,
                BiometricSample(
                    timestamp=now + i, source="test", heart_rate=70.0 + i, hrv_sdnn=40.0
                ),
            )
        summary = mon.stop_session(session.session_id)
        assert summary["total_samples"] == 10

    def test_get_state(self) -> None:
        mon = ContinuousMonitor()
        session = mon.start_session("u1")
        mon.add_sample(
            session.session_id,
            BiometricSample(timestamp=time.time(), source="test", heart_rate=75.0, coherence=0.6),
        )
        state = mon.get_state(session.session_id)
        assert state["sample_count"] == 1
        assert state["latest"]["heart_rate"] == 75.0

    def test_get_state_nonexistent(self) -> None:
        assert "error" in ContinuousMonitor().get_state("fake")

    def test_on_sample_callback(self) -> None:
        mon = ContinuousMonitor()
        session = mon.start_session("u1")
        received = []
        mon.on_sample(lambda sid, s, a: received.append(sid))
        mon.add_sample(session.session_id, BiometricSample(timestamp=time.time(), source="test"))
        assert len(received) == 1


class TestMonitorAlerts:
    def test_add_sample_no_alerts(self) -> None:
        mon = ContinuousMonitor()
        session = mon.start_session("u1")
        sample = BiometricSample(
            timestamp=time.time(), source="test", hrv_sdnn=50.0, heart_rate=72.0
        )
        assert mon.add_sample(session.session_id, sample) == []

    def test_add_sample_triggers_critical(self) -> None:
        mon = ContinuousMonitor()
        session = mon.start_session("u1")
        sample = BiometricSample(
            timestamp=time.time(), source="test", hrv_sdnn=8.0, heart_rate=130.0
        )
        alerts = mon.add_sample(session.session_id, sample)
        assert len(alerts) >= 2
        assert AlertLevel.CRITICAL in {a.level for a in alerts}

    def test_add_sample_high_stress(self) -> None:
        mon = ContinuousMonitor()
        session = mon.start_session("user1")
        sample = BiometricSample(timestamp=time.time(), source="test", stress_level=90.0)
        alerts = mon.add_sample(session.session_id, sample)
        assert any(a.metric == "stress_level" for a in alerts)

    def test_add_sample_inactive_session_drops(self) -> None:
        mon = ContinuousMonitor()
        session = mon.start_session("u1")
        mon.stop_session(session.session_id)
        sample = BiometricSample(timestamp=time.time(), source="test", hrv_sdnn=5.0)
        assert mon.add_sample(session.session_id, sample) == []

    def test_acknowledge_alert(self) -> None:
        mon = ContinuousMonitor()
        session = mon.start_session("u1")
        alerts = mon.add_sample(
            session.session_id,
            BiometricSample(timestamp=time.time(), source="test", heart_rate=125.0),
        )
        assert alerts
        assert mon.acknowledge_alert(session.session_id, alerts[0].alert_id)
        assert not mon.acknowledge_alert(session.session_id, "fake_id")
        assert not mon.acknowledge_alert("fake_session", alerts[0].alert_id)


class TestMonitorTrends:
    def test_get_trends_needs_six_samples(self) -> None:
        mon = ContinuousMonitor()
        session = mon.start_session("u1")
        assert mon.get_trends(session.session_id) == []
        now = time.time()
        for i in range(10):
            mon.add_sample(
                session.session_id,
                BiometricSample(
                    timestamp=now + i,
                    source="test",
                    hrv_sdnn=40.0 + i * 2,
                    heart_rate=70.0 - i,
                    coherence=0.5 + i * 0.03,
                ),
            )
        assert len(mon.get_trends(session.session_id)) > 0

    def test_get_trends_python_fallback(self, monkeypatch: pytest.MonkeyPatch) -> None:
        # With the Rust engine absent the change is computed in Python; force
        # that path so the pure-Python deployment is exercised regardless of build.
        monkeypatch.setattr(mon_mod, "_HAS_RUST", False)
        mon = ContinuousMonitor()
        session = mon.start_session("u1")
        _sixpack(mon, session.session_id)
        assert len(mon.get_trends(session.session_id)) > 0

    def test_heart_rate_polarity(self) -> None:
        # A sharply rising heart rate is physiologically worse → DECLINING;
        # a falling one is better → IMPROVING.
        assert _trend_for("heart_rate", [60, 60, 60, 100, 100, 100]) is TrendDirection.DECLINING
        assert _trend_for("heart_rate", [100, 100, 100, 60, 60, 60]) is TrendDirection.IMPROVING

    def test_stress_polarity(self) -> None:
        assert _trend_for("stress_level", [30, 30, 30, 70, 70, 70]) is TrendDirection.DECLINING
        assert _trend_for("stress_level", [70, 70, 70, 30, 30, 30]) is TrendDirection.IMPROVING

    def test_hrv_and_coherence_higher_is_better(self) -> None:
        assert _trend_for("hrv_sdnn", [30, 30, 30, 55, 55, 55]) is TrendDirection.IMPROVING
        assert _trend_for("hrv_sdnn", [55, 55, 55, 30, 30, 30]) is TrendDirection.DECLINING
        assert _trend_for("coherence", [0.3, 0.3, 0.3, 0.6, 0.6, 0.6]) is TrendDirection.IMPROVING

    def test_trend_stable_when_flat(self) -> None:
        assert _trend_for("heart_rate", [70, 70, 70, 70, 70, 70]) is TrendDirection.STABLE


class TestClassifyTrend:
    def test_higher_is_better(self) -> None:
        # HRV / coherence: improving threshold above declining (5, -5).
        assert _classify_trend(10.0, 5.0, -5.0) is TrendDirection.IMPROVING
        assert _classify_trend(-10.0, 5.0, -5.0) is TrendDirection.DECLINING
        assert _classify_trend(0.0, 5.0, -5.0) is TrendDirection.STABLE
        # Boundaries are inclusive.
        assert _classify_trend(5.0, 5.0, -5.0) is TrendDirection.IMPROVING
        assert _classify_trend(-5.0, 5.0, -5.0) is TrendDirection.DECLINING

    def test_lower_is_better(self) -> None:
        # Heart rate / stress: improving threshold below declining (-3, +3).
        assert _classify_trend(-10.0, -3.0, 3.0) is TrendDirection.IMPROVING
        assert _classify_trend(10.0, -3.0, 3.0) is TrendDirection.DECLINING
        assert _classify_trend(0.0, -3.0, 3.0) is TrendDirection.STABLE
        assert _classify_trend(-3.0, -3.0, 3.0) is TrendDirection.IMPROVING
        assert _classify_trend(3.0, -3.0, 3.0) is TrendDirection.DECLINING


class TestMonitorOwnerScoping:
    """A monitoring session is reachable only by the user who started it.

    Every by-id accessor takes an opt-in ``user_id``: a supplied caller resolves
    only its own session, so a foreign id is indistinguishable from a missing one
    (no cross-user read or write, no existence oracle); ``user_id=None`` is the
    unscoped internal path and stays byte-unchanged.
    """

    def test_foreign_add_sample_is_dropped(self) -> None:
        mon = ContinuousMonitor()
        session = mon.start_session("alice")
        alerts = mon.add_sample(
            session.session_id,
            BiometricSample(timestamp=time.time(), source="t", heart_rate=130.0),
            user_id="bob",
        )
        assert alerts == []
        assert mon.get_state(session.session_id, user_id="alice")["sample_count"] == 0

    def test_foreign_get_trends_is_empty_owner_sees_them(self) -> None:
        mon = ContinuousMonitor()
        session = mon.start_session("alice")
        _sixpack(mon, session.session_id)
        assert mon.get_trends(session.session_id, user_id="bob") == []
        assert len(mon.get_trends(session.session_id, user_id="alice")) > 0
        assert len(mon.get_trends(session.session_id)) > 0

    def test_foreign_get_state_is_missing(self) -> None:
        mon = ContinuousMonitor()
        session = mon.start_session("alice")
        mon.add_sample(
            session.session_id,
            BiometricSample(timestamp=time.time(), source="t", heart_rate=75.0),
        )
        assert mon.get_state(session.session_id, user_id="bob") == {"error": "not found"}
        assert mon.get_state(session.session_id, user_id="alice")["sample_count"] == 1

    def test_foreign_stop_is_refused_and_session_survives(self) -> None:
        mon = ContinuousMonitor()
        session = mon.start_session("alice")
        assert mon.stop_session(session.session_id, user_id="bob") == {"error": "not found"}
        assert (
            mon.add_sample(
                session.session_id,
                BiometricSample(timestamp=time.time(), source="t", hrv_sdnn=50.0),
                user_id="alice",
            )
            == []
        )
        assert mon.get_state(session.session_id, user_id="alice")["sample_count"] == 1
        assert "duration_s" in mon.stop_session(session.session_id, user_id="alice")

    def test_foreign_acknowledge_is_refused(self) -> None:
        mon = ContinuousMonitor()
        session = mon.start_session("alice")
        alerts = mon.add_sample(
            session.session_id,
            BiometricSample(timestamp=time.time(), source="t", heart_rate=130.0),
        )
        assert alerts
        assert not mon.acknowledge_alert(session.session_id, alerts[0].alert_id, user_id="bob")
        assert mon.acknowledge_alert(session.session_id, alerts[0].alert_id, user_id="alice")


class TestRustDelegation:
    """The pure-Python path runs in this build; forcing ``_HAS_RUST`` and
    injecting a stand-in kernel pins the delegation contract get_trends honours."""

    def test_get_trends_delegates_to_rust(self, monkeypatch: pytest.MonkeyPatch) -> None:
        monkeypatch.setattr(mon_mod, "_HAS_RUST", True)
        monkeypatch.setattr(mon_mod, "_rust_trend", lambda values, w: (2.0, 12.0), raising=False)
        mon = ContinuousMonitor()
        session = mon.start_session("u1")
        now = time.time()
        for i in range(6):
            mon.add_sample(
                session.session_id,
                BiometricSample(timestamp=now + i, source="t", hrv_sdnn=40.0 + i * 2),
            )
        trends = mon.get_trends(session.session_id)
        hrv = next(t for t in trends if t.metric == "hrv_sdnn")
        # The Rust stand-in returned change=12.0; hrv_sdnn is higher-is-better
        # (improving ≥ 5) so the delegated change classifies as IMPROVING.
        assert hrv.change_pct == 12.0
        assert hrv.direction is TrendDirection.IMPROVING
