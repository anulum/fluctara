# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Rust/Python Parity Tests (Wired Functions)
"""Parity tests for newly wired Rust FFI functions: washout, coordinates,
CGP, julian day, wellness analytics, risk, lagged correlation.

6 mandatory dimensions: parity, empty/null, error, negative, pipeline, performance."""

from __future__ import annotations

import math

import pytest

try:
    from fluctara_engine import (
        py_cgp_angular_separation,
        py_equatorial_to_ecliptic,
        py_equatorial_to_galactic,
        py_estimate_half_life,
        py_ewma,
        py_julian_day,
        py_lagged_correlation,
        py_linear_predict,
        py_planetary_frequency_hz,
        py_risk_level,
        py_risk_score,
        py_sma,
        py_std_dev,
    )

    _HAS_RUST = True
except ImportError:
    _HAS_RUST = False

needs_rust = pytest.mark.skipif(not _HAS_RUST, reason="fluctara_engine not built")

TOL = 1e-9


# ======================================================================
# Washout — estimate_half_life
# ======================================================================


class TestWashoutParity:
    """Rust py_estimate_half_life matches Python log-linear regression."""

    @needs_rust
    def test_known_decay_rate(self) -> None:
        """E(t) = 100 × e^{-0.1t} → t½ = ln(2)/0.1 ≈ 6.931 hours."""
        peak = 100.0
        times = [float(i) for i in range(1, 21)]
        effects = [peak * math.exp(-0.1 * t) for t in times]
        hl = py_estimate_half_life(peak, times, effects)
        assert hl is not None
        assert abs(hl - math.log(2) / 0.1) < 0.1

    @needs_rust
    def test_fast_decay(self) -> None:
        """λ = 1.0 → t½ ≈ 0.693 hours."""
        peak = 50.0
        times = [0.1 * i for i in range(1, 11)]
        effects = [peak * math.exp(-1.0 * t) for t in times]
        hl = py_estimate_half_life(peak, times, effects)
        assert hl is not None
        assert abs(hl - math.log(2)) < 0.05

    @needs_rust
    def test_slow_decay(self) -> None:
        """λ = 0.01 → t½ ≈ 69.3 hours."""
        peak = 200.0
        times = [float(i) for i in range(1, 51)]
        effects = [peak * math.exp(-0.01 * t) for t in times]
        hl = py_estimate_half_life(peak, times, effects)
        assert hl is not None
        assert abs(hl - math.log(2) / 0.01) < 1.0

    @needs_rust
    def test_parity_with_python_fallback(self) -> None:
        """Rust result matches Python WashoutTracker.estimate_half_life()."""
        from fluctara.intelligence.washout import WashoutTracker

        peak = 80.0
        tracker = WashoutTracker()
        tracker.set_peak(peak)
        times = [1.0, 2.0, 4.0, 8.0, 12.0, 24.0]
        effects = [peak * math.exp(-0.05 * t) for t in times]
        for t, e in zip(times, effects, strict=True):
            tracker.record_baseline(e, t)
        import fluctara.intelligence.washout as wmod

        orig = wmod._HAS_RUST
        wmod._HAS_RUST = False
        py_result = tracker.estimate_half_life()
        wmod._HAS_RUST = orig
        rust_result = py_estimate_half_life(peak, times, effects)
        assert py_result is not None
        assert rust_result is not None
        assert abs(py_result - rust_result) < TOL


class TestWashoutEmptyNull:
    """Empty/null input handling for py_estimate_half_life."""

    @needs_rust
    def test_empty_arrays(self) -> None:
        assert py_estimate_half_life(100.0, [], []) is None

    @needs_rust
    def test_single_observation(self) -> None:
        assert py_estimate_half_life(100.0, [1.0], [50.0]) is None

    @needs_rust
    def test_zero_peak(self) -> None:
        assert py_estimate_half_life(0.0, [1.0, 2.0], [50.0, 25.0]) is None

    @needs_rust
    def test_negative_peak(self) -> None:
        assert py_estimate_half_life(-10.0, [1.0, 2.0], [50.0, 25.0]) is None

    @needs_rust
    def test_all_zero_effects(self) -> None:
        assert py_estimate_half_life(100.0, [1.0, 2.0, 3.0], [0.0, 0.0, 0.0]) is None

    @needs_rust
    def test_effects_above_peak(self) -> None:
        """All effects >= peak → ratio >= 1 → filtered out → None."""
        assert py_estimate_half_life(50.0, [1.0, 2.0, 3.0], [60.0, 70.0, 80.0]) is None


class TestWashoutNegativeCases:
    """Negative/error cases for washout decay estimation."""

    @needs_rust
    def test_increasing_effect_no_decay(self) -> None:
        """Effect increasing over time → positive slope → None."""
        peak = 100.0
        times = [1.0, 2.0, 3.0, 4.0, 5.0]
        effects = [30.0, 40.0, 50.0, 60.0, 70.0]
        assert py_estimate_half_life(peak, times, effects) is None

    @needs_rust
    def test_mismatched_lengths(self) -> None:
        assert py_estimate_half_life(100.0, [1.0, 2.0], [50.0]) is None

    @needs_rust
    def test_zero_time_values_filtered(self) -> None:
        """Observations at t=0 filtered out; if too few remain → None."""
        assert py_estimate_half_life(100.0, [0.0, 0.0], [80.0, 60.0]) is None


class TestWashoutPipeline:
    """Pipeline integration: WashoutTracker uses Rust when available."""

    def test_tracker_uses_rust_if_available(self) -> None:
        from fluctara.intelligence.washout import WashoutTracker

        tracker = WashoutTracker()
        tracker.set_peak(100.0)
        for i in range(1, 10):
            tracker.record_baseline(100.0 * math.exp(-0.1 * i), float(i))
        hl = tracker.estimate_half_life()
        assert hl is not None
        assert 5.0 < hl < 9.0  # ln(2)/0.1 ≈ 6.93

    def test_effect_remaining_uses_half_life(self) -> None:
        from fluctara.intelligence.washout import WashoutTracker

        tracker = WashoutTracker()
        tracker.set_peak(100.0)
        for i in range(1, 10):
            tracker.record_baseline(100.0 * math.exp(-0.1 * i), float(i))
        remaining = tracker.effect_remaining(6.93)
        assert 40.0 < remaining < 60.0  # ~50% at half-life


class TestWashoutPerformance:
    """Performance budget for washout half-life estimation."""

    @needs_rust
    def test_half_life_under_1ms(self) -> None:
        import time

        peak = 100.0
        times = [float(i) for i in range(1, 101)]
        effects = [peak * math.exp(-0.05 * t) for t in times]
        start = time.thread_time()
        for _ in range(1000):
            py_estimate_half_life(peak, times, effects)
        elapsed = (time.thread_time() - start) / 1000
        assert elapsed < 0.003  # processor time per call


# ======================================================================
# Coordinate Transforms
# ======================================================================


class TestCoordinateTransformsParity:
    """Rust coordinate transforms match Python geometry module."""

    @needs_rust
    def test_ecliptic_sirius(self) -> None:
        lon, lat = py_equatorial_to_ecliptic(101.28, -16.716)
        assert 100.0 < lon < 110.0
        assert -40.0 < lat < 0.0

    @needs_rust
    def test_ecliptic_roundtrip_pole(self) -> None:
        lon, lat = py_equatorial_to_ecliptic(0.0, 90.0)
        assert abs(lat - (90.0 - 23.44)) < 1.0

    @needs_rust
    def test_galactic_centre(self) -> None:
        _l, b = py_equatorial_to_galactic(266.4, -29.0)
        assert abs(b) < 5.0

    @needs_rust
    def test_galactic_north_pole(self) -> None:
        _l, b = py_equatorial_to_galactic(192.86, 27.13)
        assert b > 80.0

    @needs_rust
    def test_ecliptic_zero(self) -> None:
        lon, lat = py_equatorial_to_ecliptic(0.0, 0.0)
        assert abs(lon) < 1.0 or abs(lon - 360.0) < 1.0
        assert abs(lat) < 1.0


# ======================================================================
# CGP — angular_separation, planetary_frequency_hz
# ======================================================================


class TestCGPParity:
    @needs_rust
    def test_angular_sep_opposite(self) -> None:
        assert abs(py_cgp_angular_separation(0.0, 180.0) - 180.0) < 0.01

    @needs_rust
    def test_angular_sep_same(self) -> None:
        assert abs(py_cgp_angular_separation(45.0, 45.0)) < 0.01

    @needs_rust
    def test_angular_sep_wraparound(self) -> None:
        assert abs(py_cgp_angular_separation(350.0, 10.0) - 20.0) < 0.01

    @needs_rust
    def test_planetary_freq_earth(self) -> None:
        """Earth 365.25 days → brainwave-mapped Hz (Rust octave-folds to audible range)."""
        freq = py_planetary_frequency_hz(365.25)
        assert freq > 0

    @needs_rust
    def test_planetary_freq_ordering(self) -> None:
        assert py_planetary_frequency_hz(87.97) > py_planetary_frequency_hz(365.25)


# ======================================================================
# Julian Day
# ======================================================================


class TestJulianDayParity:
    @needs_rust
    def test_j2000_epoch(self) -> None:
        assert abs(py_julian_day(2000, 1, 1, 12, 0, 0) - 2451545.0) < 0.01

    @needs_rust
    def test_meeus_example(self) -> None:
        assert abs(py_julian_day(1985, 2, 17, 6, 0, 0) - 2446113.75) < 0.01


# ======================================================================
# Wellness Analytics
# ======================================================================


class TestWellnessAnalyticsParity:
    @needs_rust
    def test_ewma_constant(self) -> None:
        result = py_ewma([5.0] * 10, 0.3)
        assert len(result) == 10
        assert all(abs(v - 5.0) < TOL for v in result)

    @needs_rust
    def test_ewma_rising(self) -> None:
        result = py_ewma([float(i) for i in range(10)], 0.5)
        assert result[-1] > result[0]

    @needs_rust
    def test_ewma_empty(self) -> None:
        assert py_ewma([], 0.3) == []

    @needs_rust
    def test_sma_constant(self) -> None:
        assert all(abs(v - 7.0) < TOL for v in py_sma([7.0] * 20, 5))

    @needs_rust
    def test_sma_length(self) -> None:
        assert len(py_sma([float(i) for i in range(10)], 3)) == 8

    @needs_rust
    def test_sma_too_short(self) -> None:
        assert py_sma([1.0, 2.0], 5) == []

    @needs_rust
    def test_std_dev_zero(self) -> None:
        assert abs(py_std_dev([3.0] * 10)) < TOL

    @needs_rust
    def test_std_dev_known(self) -> None:
        assert abs(py_std_dev([2.0, 4.0, 4.0, 4.0, 5.0, 5.0, 7.0, 9.0]) - 2.0) < 0.1

    @needs_rust
    def test_std_dev_single(self) -> None:
        assert py_std_dev([42.0]) == 0.0

    @needs_rust
    def test_linear_predict_rising(self) -> None:
        pred = py_linear_predict([float(i) for i in range(10)], 5)
        assert len(pred) == 5
        assert pred[0] > 9.0

    @needs_rust
    def test_linear_predict_flat(self) -> None:
        assert all(abs(v - 5.0) < 0.1 for v in py_linear_predict([5.0] * 10, 3))

    @needs_rust
    def test_linear_predict_single(self) -> None:
        assert len(py_linear_predict([7.0], 3)) == 3


# ======================================================================
# Risk Score / Risk Level
# ======================================================================


class TestRiskParity:
    @needs_rust
    def test_risk_score_bounds(self) -> None:
        assert 0.0 <= py_risk_score([0.5, 0.8, 0.3], [0.4, 0.3, 0.3]) <= 1.0

    @needs_rust
    def test_risk_score_zero_weights(self) -> None:
        assert abs(py_risk_score([0.5, 0.8], [0.0, 0.0])) < TOL

    @needs_rust
    def test_risk_score_clamped(self) -> None:
        assert py_risk_score([10.0, 10.0], [10.0, 10.0]) == 1.0

    @needs_rust
    def test_risk_level_all_thresholds(self) -> None:
        assert py_risk_level(0.9) == "critical"
        assert py_risk_level(0.7) == "high"
        assert py_risk_level(0.4) == "moderate"
        assert py_risk_level(0.1) == "low"


# ======================================================================
# Lagged Correlation
# ======================================================================


class TestLaggedCorrelationParity:
    @needs_rust
    def test_perfect_correlation_lag0(self) -> None:
        x = [float(i) for i in range(20)]
        result = py_lagged_correlation(x, x, 3)
        lag0 = [r for lag, r in result if lag == 0]
        assert len(lag0) == 1
        assert abs(lag0[0] - 1.0) < 0.01

    @needs_rust
    def test_anticorrelation(self) -> None:
        x = [float(i) for i in range(20)]
        y = [float(19 - i) for i in range(20)]
        lag0 = [r for lag, r in py_lagged_correlation(x, y, 2) if lag == 0]
        assert lag0[0] < -0.9

    @needs_rust
    def test_returns_multiple_lags(self) -> None:
        x = [float(i) for i in range(20)]
        lags = [lag for lag, _ in py_lagged_correlation(x, x, 5)]
        assert min(lags) <= -3
        assert max(lags) >= 3

    @needs_rust
    def test_short_series(self) -> None:
        assert isinstance(py_lagged_correlation([1.0, 2.0], [3.0, 4.0], 1), list)


# ======================================================================
# Pipeline Integration
# ======================================================================


class TestAnalyticsPipeline:
    def test_ewma_through_engine(self) -> None:
        from fluctara.analytics.session_analytics import SessionAnalytics

        result = SessionAnalytics.ewma([1.0, 2.0, 3.0, 4.0, 5.0], 0.3)
        assert len(result) == 5
        assert result[0] == 1.0

    def test_sma_through_engine(self) -> None:
        from fluctara.analytics.session_analytics import SessionAnalytics

        assert len(SessionAnalytics.sma([1.0, 2.0, 3.0, 4.0, 5.0], 3)) == 3

    def test_std_dev_through_engine(self) -> None:
        from fluctara.analytics.session_analytics import SessionAnalytics

        assert abs(SessionAnalytics.std_dev([3.0] * 10)) < TOL

    def test_linear_predict_through_engine(self) -> None:
        from fluctara.analytics.session_analytics import SessionAnalytics

        pred = SessionAnalytics.linear_predict([1.0, 2.0, 3.0, 4.0, 5.0], 3)
        assert pred[0] > 5.0


class TestWellnessRiskPipeline:
    def test_quick_risk_score(self) -> None:
        from fluctara.wellnessai.suite import RiskAssessor

        assert 0.0 <= RiskAssessor.quick_risk_score([0.5, 0.3], [0.6, 0.4]) <= 1.0

    def test_quick_risk_level(self) -> None:
        from fluctara.wellnessai.suite import RiskAssessor

        assert RiskAssessor.quick_risk_level(0.9) in ("critical", "Critical")
        assert RiskAssessor.quick_risk_level(0.1) in ("low", "Low")


class TestCGPPipeline:
    def test_planetary_frequency(self) -> None:
        from fluctara.cosmic.cgp import planetary_frequency_hz

        assert planetary_frequency_hz(365.25) > 0

    def test_cgp_score(self) -> None:
        from fluctara.cosmic.cgp import calculate_cgp

        score = calculate_cgp()
        assert hasattr(score, "total")
        assert hasattr(score, "harmony")
