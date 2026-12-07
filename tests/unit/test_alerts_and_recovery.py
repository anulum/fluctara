# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Test Alerts And Recovery
"""Tests for space weather alerts, HRV correlation, circuit breaker, retry, fallback."""

from __future__ import annotations

import pytest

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


def test_alerts_report_quiet_conditions_without_advice() -> None:
    """Below Kp 5 with ordinary wind, one informational no-storm entry is reported."""
    alerts = evaluate_alerts(1.5)
    assert [(a.severity, a.event_type) for a in alerts] == [(AlertSeverity.INFO, "no_storm")]
    assert alerts[0].message == "No geomagnetic storm (Kp 1.5)"
    assert not hasattr(alerts[0], "recommendation")


@pytest.mark.parametrize(
    ("kp", "level", "severity"),
    [
        (5.0, "G1", AlertSeverity.WATCH),
        (6.0, "G2", AlertSeverity.WARNING),
        (7.33, "G3", AlertSeverity.WARNING),
        (8.67, "G4", AlertSeverity.ALERT),
        (9.0, "G5", AlertSeverity.ALERT),
    ],
)
def test_alerts_name_the_noaa_storm_level(kp: float, level: str, severity: AlertSeverity) -> None:
    """Each NOAA G level maps to its severity and is named in the message."""
    (alert,) = evaluate_alerts(kp)
    assert alert.event_type == "geomagnetic_storm"
    assert alert.severity is severity
    assert level in alert.message
    assert alert.kp_index == kp
    assert alert.timestamp


def test_alerts_report_high_speed_solar_wind_alone_and_with_a_storm() -> None:
    """Wind above 600 km/s is reported, alone or beside a storm; 600 itself is not."""
    assert [a.event_type for a in evaluate_alerts(1.0, solar_wind_speed=700.0)] == [
        "high_speed_solar_wind"
    ]
    assert [a.event_type for a in evaluate_alerts(6.0, solar_wind_speed=650.0)] == [
        "geomagnetic_storm",
        "high_speed_solar_wind",
    ]
    assert [a.event_type for a in evaluate_alerts(2.0, solar_wind_speed=600.0)] == ["no_storm"]


# --- HRV correlation ---


def test_correlate_hrv_kp_reports_r_and_p() -> None:
    """A perfectly inverse series has r = -1 and p = 0, with the means and count."""
    result = correlate_hrv_kp([(2.0, 45.0), (3.0, 40.0), (4.0, 35.0), (5.0, 30.0)])
    assert result is not None
    assert result.correlation_coefficient == -1.0
    assert result.p_value == 0.0
    assert result.sample_count == 4
    assert (result.kp_index, result.hrv_rmssd) == (3.5, 37.5)


def test_correlate_hrv_kp_needs_three_readings() -> None:
    """Two readings are not enough."""
    assert correlate_hrv_kp([(1.0, 50.0), (2.0, 45.0)]) is None


def test_correlate_hrv_kp_constant_series_is_undefined() -> None:
    """A constant series has no correlation coefficient rather than a zero one."""
    result = correlate_hrv_kp([(3.0, 50.0), (3.0, 50.0), (3.0, 50.0)])
    assert result is not None
    assert result.correlation_coefficient is None
    assert result.p_value is None


def test_correlate_hrv_kp_p_value_matches_student_t() -> None:
    """The p-value equals the two-sided Student-t tail for r on n - 2 degrees of freedom."""
    readings = [(1.0, 60.0), (5.0, 20.0), (9.0, 5.0), (4.0, 30.0), (2.0, 41.0)]
    result = correlate_hrv_kp(readings)
    assert result is not None
    r = result.correlation_coefficient
    assert r is not None and -1.0 < r < 0.0
    from scipy import stats

    expected = stats.pearsonr([k for k, _ in readings], [h for _, h in readings])
    assert r == pytest.approx(expected.statistic, abs=5e-4)
    assert result.p_value == pytest.approx(expected.pvalue, rel=1e-4)


# --- Circuit breaker ---


def test_circuit_breaker_starts_closed() -> None:
    """A new breaker is closed and available."""
    cb = CircuitBreaker()
    assert cb.state == CircuitState.CLOSED
    assert cb.is_available is True


def test_circuit_breaker_opens_after_threshold() -> None:
    """The breaker opens on the failure that reaches the threshold."""
    cb = CircuitBreaker(failure_threshold=3)
    cb.record_failure()
    cb.record_failure()
    assert cb.state == CircuitState.CLOSED
    cb.record_failure()
    assert _state_of(cb) == CircuitState.OPEN
    assert cb.is_available is False


def test_circuit_breaker_half_open_after_timeout() -> None:
    """With no recovery timeout an open breaker reads as half-open."""
    cb = CircuitBreaker(failure_threshold=1, recovery_timeout_s=0.0)
    cb.record_failure()
    # With 0 timeout, state property immediately transitions to half_open
    assert cb.state == CircuitState.HALF_OPEN


def test_circuit_breaker_closes_after_success() -> None:
    """Half-open trials remain half-open until the configured success threshold is met."""
    cb = CircuitBreaker(failure_threshold=1, recovery_timeout_s=0.0, success_threshold=1)
    cb.record_failure()
    _ = cb.state  # triggers half_open
    cb.record_success()
    assert cb.state == CircuitState.CLOSED

    multi = CircuitBreaker(failure_threshold=1, recovery_timeout_s=0.0, success_threshold=2)
    multi.record_failure()
    assert _state_of(multi) == CircuitState.HALF_OPEN
    multi.record_success()
    assert _state_of(multi) == CircuitState.HALF_OPEN
    assert multi.stats().success_count == 1
    multi.record_success()
    assert _state_of(multi) == CircuitState.CLOSED
    assert multi.stats().failure_count == 0


def test_circuit_breaker_stats() -> None:
    """Stats count failures and record the last success and failure times."""
    cb = CircuitBreaker()
    cb.record_success()
    cb.record_failure()
    stats = cb.stats()
    assert stats.failure_count == 1
    assert stats.last_success_time is not None
    assert stats.last_failure_time is not None


def test_circuit_breaker_reset() -> None:
    """Reset closes an open breaker."""
    cb = CircuitBreaker(failure_threshold=1)
    cb.record_failure()
    assert cb.state == CircuitState.OPEN
    cb.reset()
    assert _state_of(cb) == CircuitState.CLOSED


def test_circuit_breaker_success_decrements() -> None:
    """A success lowers the failure count by one."""
    cb = CircuitBreaker(failure_threshold=5)
    cb.record_failure()
    cb.record_failure()
    assert cb.stats().failure_count == 2
    cb.record_success()
    assert cb.stats().failure_count == 1


# --- Retry policy ---


def test_retry_should_retry() -> None:
    """Retries are allowed below the attempt limit only."""
    rp = RetryPolicy(max_attempts=3)
    assert rp.should_retry(0) is True
    assert rp.should_retry(2) is True
    assert rp.should_retry(3) is False


def test_retry_exponential_backoff() -> None:
    """Delays double from the base and stop at the maximum."""
    rp = RetryPolicy(base_delay_s=1.0, max_delay_s=10.0)
    assert rp.get_delay(0) == 1.0
    assert rp.get_delay(1) == 2.0
    assert rp.get_delay(2) == 4.0
    assert rp.get_delay(3) == 8.0
    assert rp.get_delay(4) == 10.0  # capped


def test_retry_max_delay() -> None:
    """A late attempt waits the maximum delay."""
    rp = RetryPolicy(max_delay_s=5.0)
    assert rp.get_delay(100) == 5.0


# --- Fallback registry ---


def test_fallback_register_and_get() -> None:
    """A registered fallback is returned by name."""
    fb = FallbackRegistry()
    fb.register("audio", {"status": "degraded"})
    assert fb.get("audio") == {"status": "degraded"}


def test_fallback_has() -> None:
    """has reports whether a fallback is registered."""
    fb = FallbackRegistry()
    assert fb.has("x") is False
    fb.register("x", 42)
    assert fb.has("x") is True


def test_fallback_missing() -> None:
    """An unknown fallback name returns None."""
    fb = FallbackRegistry()
    assert fb.get("nonexistent") is None
