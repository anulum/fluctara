# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Test Alerts And Recovery
"""Tests for space weather alerts, HRV correlation, circuit breaker, retry, fallback."""

from __future__ import annotations

from fluctara.middleware.error_recovery import (
    CircuitBreaker,
    CircuitState,
    FallbackRegistry,
    RetryPolicy,
)
from fluctara.spaceweather.alerts import (
    AlertSeverity,
    correlate_hrv_kp,
    evaluate_alerts,
)

# --- Space weather alerts ---


def _state_of(cb: CircuitBreaker) -> CircuitState:
    """Read the breaker state through a function boundary.

    A bare ``cb.state`` read stays literal-narrowed from the previous assert
    (mypy does not invalidate member narrowing on ``record_failure()``/
    ``reset()`` calls), which turns the follow-up comparison into a
    non-overlap false positive.
    """
    return cb.state


def test_alerts_quiet() -> None:
    alerts = evaluate_alerts(1.5)
    assert len(alerts) == 1
    assert alerts[0].severity == AlertSeverity.INFO
    assert alerts[0].event_type == "quiet"


def test_alerts_watch() -> None:
    alerts = evaluate_alerts(4.2)
    assert any(a.severity == AlertSeverity.WATCH for a in alerts)


def test_alerts_warning() -> None:
    alerts = evaluate_alerts(5.5)
    assert any(a.severity == AlertSeverity.WARNING for a in alerts)


def test_alerts_alert() -> None:
    alerts = evaluate_alerts(7.5)
    assert any(a.severity == AlertSeverity.ALERT for a in alerts)


def test_alerts_solar_wind() -> None:
    alerts = evaluate_alerts(1.0, solar_wind_speed=700.0)
    types = [a.event_type for a in alerts]
    assert "solar_wind" in types


def test_alerts_combined() -> None:
    alerts = evaluate_alerts(6.0, solar_wind_speed=650.0)
    assert len(alerts) >= 2


def test_alerts_has_timestamp() -> None:
    alerts = evaluate_alerts(3.0)
    assert all(a.timestamp for a in alerts)


def test_alerts_has_recommendation() -> None:
    alerts = evaluate_alerts(8.0)
    assert all(len(a.recommendation) > 0 for a in alerts)


# --- HRV correlation ---


def test_correlate_hrv_kp_basic() -> None:
    readings = [(2.0, 45.0), (3.0, 40.0), (4.0, 35.0), (5.0, 30.0)]
    result = correlate_hrv_kp(readings)
    assert result is not None
    assert result.correlation_coefficient < 0  # inverse relationship


def test_correlate_hrv_kp_too_few() -> None:
    result = correlate_hrv_kp([(1.0, 50.0), (2.0, 45.0)])
    assert result is None


def test_correlate_hrv_kp_constant() -> None:
    readings = [(3.0, 50.0), (3.0, 50.0), (3.0, 50.0)]
    result = correlate_hrv_kp(readings)
    assert result is not None
    assert result.correlation_coefficient == 0.0


def test_correlate_hrv_kp_sensitivity() -> None:
    readings = [(1.0, 60.0), (5.0, 20.0), (9.0, 5.0)]
    result = correlate_hrv_kp(readings)
    assert result is not None
    assert result.sensitivity_score > 0


# --- Circuit breaker ---


def test_circuit_breaker_starts_closed() -> None:
    cb = CircuitBreaker()
    assert cb.state == CircuitState.CLOSED
    assert cb.is_available is True


def test_circuit_breaker_opens_after_threshold() -> None:
    cb = CircuitBreaker(failure_threshold=3)
    cb.record_failure()
    cb.record_failure()
    assert cb.state == CircuitState.CLOSED
    cb.record_failure()
    assert _state_of(cb) == CircuitState.OPEN
    assert cb.is_available is False


def test_circuit_breaker_half_open_after_timeout() -> None:
    cb = CircuitBreaker(failure_threshold=1, recovery_timeout_s=0.0)
    cb.record_failure()
    # With 0 timeout, state property immediately transitions to half_open
    assert cb.state == CircuitState.HALF_OPEN


def test_circuit_breaker_closes_after_success() -> None:
    cb = CircuitBreaker(failure_threshold=1, recovery_timeout_s=0.0, success_threshold=1)
    cb.record_failure()
    _ = cb.state  # triggers half_open
    cb.record_success()
    assert cb.state == CircuitState.CLOSED


def test_circuit_breaker_stats() -> None:
    cb = CircuitBreaker()
    cb.record_success()
    cb.record_failure()
    stats = cb.stats()
    assert stats.failure_count == 1
    assert stats.last_success_time is not None
    assert stats.last_failure_time is not None


def test_circuit_breaker_reset() -> None:
    cb = CircuitBreaker(failure_threshold=1)
    cb.record_failure()
    assert cb.state == CircuitState.OPEN
    cb.reset()
    assert _state_of(cb) == CircuitState.CLOSED


def test_circuit_breaker_success_decrements() -> None:
    cb = CircuitBreaker(failure_threshold=5)
    cb.record_failure()
    cb.record_failure()
    assert cb.stats().failure_count == 2
    cb.record_success()
    assert cb.stats().failure_count == 1


# --- Retry policy ---


def test_retry_should_retry() -> None:
    rp = RetryPolicy(max_attempts=3)
    assert rp.should_retry(0) is True
    assert rp.should_retry(2) is True
    assert rp.should_retry(3) is False


def test_retry_exponential_backoff() -> None:
    rp = RetryPolicy(base_delay_s=1.0, max_delay_s=10.0)
    assert rp.get_delay(0) == 1.0
    assert rp.get_delay(1) == 2.0
    assert rp.get_delay(2) == 4.0
    assert rp.get_delay(3) == 8.0
    assert rp.get_delay(4) == 10.0  # capped


def test_retry_max_delay() -> None:
    rp = RetryPolicy(max_delay_s=5.0)
    assert rp.get_delay(100) == 5.0


# --- Fallback registry ---


def test_fallback_register_and_get() -> None:
    fb = FallbackRegistry()
    fb.register("audio", {"status": "degraded"})
    assert fb.get("audio") == {"status": "degraded"}


def test_fallback_has() -> None:
    fb = FallbackRegistry()
    assert fb.has("x") is False
    fb.register("x", 42)
    assert fb.has("x") is True


def test_fallback_missing() -> None:
    fb = FallbackRegistry()
    assert fb.get("nonexistent") is None
