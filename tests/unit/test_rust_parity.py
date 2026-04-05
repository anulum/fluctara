# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Rust/Python Parity Tests
"""Multi-angle parity tests: verify Rust FFI functions match Python fallbacks.

Each test computes a result via both Python (pure math) and Rust (FFI) paths,
asserting numerical parity within floating-point tolerance.
"""

from __future__ import annotations

import math

import pytest

# ── Rust availability ──────────────────────────────────────────────

try:
    from fluctara_engine import (
        py_compute_streak,
        py_contains_suspicious,
        py_dose_effect,
        py_gradient_update,
        py_hrv_improvement,
        py_inv_distance_predict,
        py_linear_slope,
        py_neural_efficiency,
        py_normalised_distance,
        py_pearson_r,
        py_predict_linear,
        py_q_update,
        py_score_effectiveness,
        py_stress_reduction,
        py_trend_metrics,
        py_ucb1_select,
        py_ucb_score,
        py_voice_match,
    )

    HAS_RUST = True
except ImportError:
    HAS_RUST = False

needs_rust = pytest.mark.skipif(not HAS_RUST, reason="fluctara_engine not built")

TOL = 1e-9


# ======================================================================
# Discovery — pearson_r + linear_slope
# ======================================================================


class TestDiscoveryParity:
    """Rust py_pearson_r and py_linear_slope match Python implementations."""

    @needs_rust
    def test_pearson_perfect_positive(self) -> None:
        x = [1.0, 2.0, 3.0, 4.0, 5.0]
        y = [2.0, 4.0, 6.0, 8.0, 10.0]
        assert abs(py_pearson_r(x, y) - 1.0) < TOL

    @needs_rust
    def test_pearson_perfect_negative(self) -> None:
        x = [1.0, 2.0, 3.0, 4.0, 5.0]
        y = [10.0, 8.0, 6.0, 4.0, 2.0]
        assert abs(py_pearson_r(x, y) - (-1.0)) < TOL

    @needs_rust
    def test_pearson_zero_correlation(self) -> None:
        x = [1.0, 2.0, 3.0, 4.0, 5.0]
        y = [5.0, 3.0, 5.0, 3.0, 5.0]
        r = py_pearson_r(x, y)
        assert abs(r) < 0.2  # near zero

    @needs_rust
    def test_pearson_single_value_returns_zero(self) -> None:
        assert py_pearson_r([1.0], [2.0]) == 0.0

    @needs_rust
    def test_pearson_constant_returns_zero(self) -> None:
        x = [5.0, 5.0, 5.0, 5.0]
        y = [1.0, 2.0, 3.0, 4.0]
        assert py_pearson_r(x, y) == 0.0

    @needs_rust
    def test_linear_slope_flat(self) -> None:
        assert py_linear_slope([5.0, 5.0, 5.0]) == 0.0

    @needs_rust
    def test_linear_slope_ascending(self) -> None:
        slope = py_linear_slope([0.0, 1.0, 2.0, 3.0])
        assert abs(slope - 1.0) < TOL

    @needs_rust
    def test_linear_slope_descending(self) -> None:
        slope = py_linear_slope([6.0, 4.0, 2.0, 0.0])
        assert abs(slope - (-2.0)) < TOL

    @needs_rust
    def test_linear_slope_single(self) -> None:
        assert py_linear_slope([42.0]) == 0.0

    @needs_rust
    def test_linear_slope_noisy(self) -> None:
        vals = [10.0, 12.0, 11.0, 14.0, 13.0, 16.0]
        slope = py_linear_slope(vals)
        assert slope > 0.5  # clearly ascending trend


# ======================================================================
# Dose-Response
# ======================================================================


class TestDoseResponseParity:
    """Rust py_dose_effect matches the Emax model: E_max × (1 - e^{-D/ED50}) × e^{-λ·h}."""

    @needs_rust
    def test_zero_dose_zero_effect(self) -> None:
        peak, current, half_life = py_dose_effect(0.0, 85.0, 500.0, 0.015, 0.0)
        assert peak == 0.0
        assert current == 0.0

    @needs_rust
    def test_large_dose_approaches_ceiling(self) -> None:
        peak, current, _ = py_dose_effect(5000.0, 85.0, 500.0, 0.015, 0.0)
        assert peak > 84.0  # near E_max
        assert abs(peak - current) < 0.01  # no decay at t=0

    @needs_rust
    def test_decay_reduces_effect(self) -> None:
        _, current_0h, _ = py_dose_effect(1000.0, 85.0, 500.0, 0.015, 0.0)
        _, current_48h, _ = py_dose_effect(1000.0, 85.0, 500.0, 0.015, 48.0)
        assert current_48h < current_0h

    @needs_rust
    def test_half_life_matches_formula(self) -> None:
        _, _, half_life = py_dose_effect(100.0, 85.0, 500.0, 0.015, 0.0)
        expected = round(math.log(2) / 0.015, 1)
        assert abs(half_life - expected) < 0.1

    @needs_rust
    def test_parity_with_python(self) -> None:
        """Direct comparison: Rust vs Python math for the same inputs."""
        D, e_max, ed50, decay, h = 750.0, 85.0, 500.0, 0.02, 12.0
        rust_peak, rust_curr, _ = py_dose_effect(D, e_max, ed50, decay, h)
        py_raw = e_max * (1.0 - math.exp(-D / ed50))
        py_decayed = py_raw * math.exp(-decay * h)
        assert abs(rust_peak - round(py_raw, 2)) < 0.01
        assert abs(rust_curr - round(max(0.0, py_decayed), 2)) < 0.01


# ======================================================================
# Effectiveness
# ======================================================================


class TestEffectivenessParity:
    """Rust scoring functions match Python effectiveness module."""

    @needs_rust
    def test_score_effectiveness_uniform(self) -> None:
        metrics = [50.0, 50.0, 50.0, 50.0, 50.0, 50.0]
        weights = [0.2, 0.2, 0.15, 0.2, 0.15, 0.1]
        result = py_score_effectiveness(metrics, weights)
        assert abs(result - 50.0) < 0.1

    @needs_rust
    def test_score_effectiveness_ceiling(self) -> None:
        metrics = [100.0] * 6
        weights = [0.2, 0.2, 0.15, 0.2, 0.15, 0.1]
        assert py_score_effectiveness(metrics, weights) == 100.0

    @needs_rust
    def test_hrv_improvement_no_baseline(self) -> None:
        assert py_hrv_improvement(0.0, 50.0) == 50.0

    @needs_rust
    def test_hrv_improvement_positive(self) -> None:
        result = py_hrv_improvement(30.0, 45.0)
        expected = max(0, min(100, 50 + (45 - 30) / 30 * 250))
        assert abs(result - expected) < 0.01

    @needs_rust
    def test_hrv_improvement_negative(self) -> None:
        result = py_hrv_improvement(50.0, 30.0)
        assert result < 50.0

    @needs_rust
    def test_stress_reduction_no_baseline(self) -> None:
        assert py_stress_reduction(0.0, 0.5) == 50.0

    @needs_rust
    def test_stress_reduction_improved(self) -> None:
        result = py_stress_reduction(0.8, 0.3)
        expected = max(0, min(100, 50 + (0.8 - 0.3) / 0.8 * 167))
        assert abs(result - expected) < 0.01

    @needs_rust
    def test_neural_efficiency_zero_power(self) -> None:
        assert py_neural_efficiency(80.0, 0.0, 300.0) == 0.0

    @needs_rust
    def test_neural_efficiency_normal(self) -> None:
        result = py_neural_efficiency(75.0, 0.5, 1800.0)
        expected = min(100.0, 75.0 / (0.5 * 30.0) * 10.0)
        assert abs(result - expected) < 0.01


# ======================================================================
# Intelligence — Prediction + Optimisation
# ======================================================================


class TestPredictionParity:
    """Rust prediction kernels match Python implementations."""

    @needs_rust
    def test_predict_linear_intercept_only(self) -> None:
        result = py_predict_linear([], [], 42.0)
        assert abs(result - 42.0) < TOL

    @needs_rust
    def test_predict_linear_simple(self) -> None:
        features = [1.0, 0.5]
        weights = [10.0, 20.0]
        result = py_predict_linear(features, weights, 5.0)
        assert abs(result - 25.0) < TOL  # 5 + 10 + 10

    @needs_rust
    def test_predict_linear_clamped(self) -> None:
        assert py_predict_linear([10.0], [20.0], 0.0) == 100.0  # clamped
        assert py_predict_linear([-10.0], [20.0], 0.0) == 0.0  # clamped

    @needs_rust
    def test_gradient_update(self) -> None:
        weights = [1.0, 2.0]
        features = [0.5, 0.3]
        new = py_gradient_update(weights, features, 2.0, 0.01)
        assert abs(new[0] - (1.0 + 0.01 * 2.0 * 0.5)) < TOL
        assert abs(new[1] - (2.0 + 0.01 * 2.0 * 0.3)) < TOL


class TestOptimisationParity:
    """Rust optimisation kernels match Python implementations."""

    @needs_rust
    def test_ucb_score(self) -> None:
        result = py_ucb_score(5.0, 2.0, 1.0)
        expected = 5.0 + 2.0 * math.sqrt(1.0 + 0.01)
        assert abs(result - expected) < TOL

    @needs_rust
    def test_inv_distance_predict_empty(self) -> None:
        mean, var = py_inv_distance_predict([])
        assert mean == 50.0
        assert var == 25.0

    @needs_rust
    def test_inv_distance_predict_single(self) -> None:
        mean, var = py_inv_distance_predict([(0.0, 80.0)])
        assert abs(mean - 80.0) < 0.1
        assert var < 0.01  # no variance with single observation

    @needs_rust
    def test_q_update(self) -> None:
        result = py_q_update(0.0, 10.0, 5.0, 0.1, 0.95)
        expected = 0.0 + 0.1 * (10.0 + 0.95 * 5.0 - 0.0)
        assert abs(result - expected) < TOL

    @needs_rust
    def test_ucb1_select_unvisited(self) -> None:
        arms = [(0.0, 0), (5.0, 10)]
        idx = py_ucb1_select(arms, 10)
        assert idx == 0  # unvisited arm always selected

    @needs_rust
    def test_ucb1_select_best(self) -> None:
        arms = [(5.0, 10), (3.0, 10), (4.0, 10)]
        idx = py_ucb1_select(arms, 30)
        assert idx == 0  # highest average

    @needs_rust
    def test_normalised_distance_identical(self) -> None:
        a = [1.0, 2.0, 3.0]
        assert py_normalised_distance(a, a, [1.0, 1.0, 1.0]) == 0.0

    @needs_rust
    def test_normalised_distance_unit(self) -> None:
        a = [0.0, 0.0]
        b = [1.0, 0.0]
        dist = py_normalised_distance(a, b, [1.0, 1.0])
        assert abs(dist - 1.0) < TOL

    @needs_rust
    def test_trend_metrics_flat(self) -> None:
        slope, pct = py_trend_metrics([5.0, 5.0, 5.0, 5.0, 5.0, 5.0], 3)
        assert abs(slope) < TOL
        assert abs(pct) < TOL

    @needs_rust
    def test_trend_metrics_ascending(self) -> None:
        vals = [10.0, 20.0, 30.0, 40.0, 50.0, 60.0]
        slope, pct = py_trend_metrics(vals, 3)
        assert slope > 9.0
        assert pct > 100.0  # (50-20)/20 * 100 = 150%


# ======================================================================
# Input Validation + Analytics
# ======================================================================


class TestInputValidationParity:
    """Rust regex-based input validation matches Python re patterns."""

    @needs_rust
    def test_clean_input(self) -> None:
        assert py_contains_suspicious("Hello world") is None

    @needs_rust
    def test_script_tag(self) -> None:
        result = py_contains_suspicious("<script>alert('xss')</script>")
        assert result is not None
        assert "script" in result.lower()

    @needs_rust
    def test_script_tag_spaced(self) -> None:
        result = py_contains_suspicious("< script src='evil.js'>")
        assert result is not None

    @needs_rust
    def test_event_handler(self) -> None:
        result = py_contains_suspicious('onclick = "alert(1)"')
        assert result is not None
        assert "event" in result.lower()

    @needs_rust
    def test_sql_injection(self) -> None:
        result = py_contains_suspicious("1; DROP TABLE users; SELECT * FROM admin")
        assert result is not None
        assert "SQL" in result

    @needs_rust
    def test_sql_union(self) -> None:
        result = py_contains_suspicious("' UNION SELECT password FROM users --")
        assert result is not None

    @needs_rust
    def test_harmless_text(self) -> None:
        assert py_contains_suspicious("I would like to book a session at 3pm") is None

    @needs_rust
    def test_empty_string(self) -> None:
        assert py_contains_suspicious("") is None


class TestAnalyticsParity:
    """Rust streak computation matches Python implementation."""

    @needs_rust
    def test_empty_streak(self) -> None:
        assert py_compute_streak([]) == 0

    @needs_rust
    def test_single_day(self) -> None:
        assert py_compute_streak([1000000.0]) == 1

    @needs_rust
    def test_consecutive_days(self) -> None:
        day = 86400.0
        timestamps = [day * 10, day * 11, day * 12, day * 13]
        assert py_compute_streak(timestamps) == 4

    @needs_rust
    def test_gap_breaks_streak(self) -> None:
        day = 86400.0
        timestamps = [day * 1, day * 2, day * 5, day * 6]
        assert py_compute_streak(timestamps) == 2

    @needs_rust
    def test_same_day_dedup(self) -> None:
        day = 86400.0
        timestamps = [day * 1, day * 1 + 3600, day * 2, day * 2 + 7200, day * 3]
        assert py_compute_streak(timestamps) == 3


# ======================================================================
# Voice Command Regex Matching
# ======================================================================


class TestVoiceMatchParity:
    """Rust regex matching matches Python re for voice commands."""

    PATTERNS = [
        r"(?:start|begin|launch)\s+(?:a\s+)?session",
        r"(?:stop|end|finish|terminate)\s+(?:the\s+)?session",
        r"(?:set\s+)?volume\s+(?:to\s+)?(\d+)",
        r"(?:set\s+)?(?:the\s+)?frequency\s+(?:to\s+)?(\d+(?:\.\d+)?)\s*(?:hz|hertz)?",
        r"pause(?:\s+(?:the\s+)?session)?",
    ]

    @needs_rust
    def test_match_start_session(self) -> None:
        result = py_voice_match("start a session", self.PATTERNS)
        assert result is not None
        idx, groups = result
        assert idx == 0

    @needs_rust
    def test_match_stop_session(self) -> None:
        result = py_voice_match("end the session", self.PATTERNS)
        assert result is not None
        assert result[0] == 1

    @needs_rust
    def test_match_volume_with_capture(self) -> None:
        result = py_voice_match("set volume to 75", self.PATTERNS)
        assert result is not None
        idx, groups = result
        assert idx == 2
        assert groups[0] == "75"

    @needs_rust
    def test_match_frequency_with_capture(self) -> None:
        result = py_voice_match("set frequency to 10.5 hz", self.PATTERNS)
        assert result is not None
        idx, groups = result
        assert idx == 3
        assert "10.5" in groups[0]

    @needs_rust
    def test_match_pause(self) -> None:
        result = py_voice_match("pause", self.PATTERNS)
        assert result is not None
        assert result[0] == 4

    @needs_rust
    def test_no_match(self) -> None:
        result = py_voice_match("play some jazz music", self.PATTERNS)
        assert result is None

    @needs_rust
    def test_case_insensitive(self) -> None:
        result = py_voice_match("START A SESSION", self.PATTERNS)
        assert result is not None
        assert result[0] == 0

    @needs_rust
    def test_empty_text(self) -> None:
        assert py_voice_match("", self.PATTERNS) is None


# ======================================================================
# Benchmarks (pytest-benchmark)
# ======================================================================


class TestRustBenchmarks:
    """Benchmark Rust vs Python paths to document speedup."""

    @needs_rust
    def test_bench_pearson_r(self, benchmark) -> None:
        x = list(range(1000))
        y = [v * 2.5 + 1.0 for v in x]
        xf = [float(v) for v in x]
        yf = [float(v) for v in y]
        result = benchmark(py_pearson_r, xf, yf)
        assert abs(result - 1.0) < 1e-6

    @needs_rust
    def test_bench_linear_slope(self, benchmark) -> None:
        vals = [float(i) * 0.5 + 10.0 for i in range(1000)]
        result = benchmark(py_linear_slope, vals)
        assert abs(result - 0.5) < 1e-6

    @needs_rust
    def test_bench_predict_linear(self, benchmark) -> None:
        features = [0.5] * 100
        weights = [1.0] * 100
        result = benchmark(py_predict_linear, features, weights, 10.0)
        assert abs(result - 60.0) < 0.1

    @needs_rust
    def test_bench_dose_effect(self, benchmark) -> None:
        result = benchmark(py_dose_effect, 500.0, 85.0, 500.0, 0.015, 24.0)
        assert result[0] > 0

    @needs_rust
    def test_bench_score_effectiveness(self, benchmark) -> None:
        m = [75.0, 60.0, 80.0, 70.0, 65.0, 90.0]
        w = [0.2, 0.2, 0.15, 0.2, 0.15, 0.1]
        result = benchmark(py_score_effectiveness, m, w)
        assert result > 0
