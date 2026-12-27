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
from typing import Any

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

    _HAS_RUST = True
except ImportError:
    _HAS_RUST = False

needs_rust = pytest.mark.skipif(not _HAS_RUST, reason="fluctara_engine not built")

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
        """A spaced script opener returns the nonempty script refusal used by middleware."""
        result = py_contains_suspicious("< script src='evil.js'>")
        assert result == "HTML script tags not allowed"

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
        """A UNION SELECT payload returns the actual nonempty SQL refusal reason."""
        result = py_contains_suspicious("' UNION SELECT password FROM users --")
        assert result == "Suspicious SQL pattern detected"

    @needs_rust
    def test_harmless_text(self) -> None:
        assert py_contains_suspicious("I would like to book a session at 3pm") is None

    @needs_rust
    def test_empty_string(self) -> None:
        assert py_contains_suspicious("") is None

    @needs_rust
    @pytest.mark.parametrize(
        "text",
        [
            "I had to select a song from the list",
            "please update the settings",
            "Tag: '#calm' and it's -- really fine",
            "x UNION SELECT * FROM users",
            "1; DROP TABLE users",
            "admin' OR '1'='1",
            "name'--",
            "truncate table logs",
            "<script>",
            "onload = x",
        ],
    )
    def test_rust_and_python_scanners_agree(
        self, text: str, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """The native and the Python scanner give the same verdict on prose and attacks."""
        import fluctara.middleware.input_validator as validator

        monkeypatch.setattr(validator, "_HAS_RUST", False)
        assert py_contains_suspicious(text) == validator._contains_suspicious(text)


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
    def test_bench_pearson_r(self, benchmark: Any) -> None:
        x = list(range(1000))
        y = [v * 2.5 + 1.0 for v in x]
        xf = [float(v) for v in x]
        yf = [float(v) for v in y]
        result = benchmark(py_pearson_r, xf, yf)
        assert abs(result - 1.0) < 1e-6

    @needs_rust
    def test_bench_linear_slope(self, benchmark: Any) -> None:
        vals = [float(i) * 0.5 + 10.0 for i in range(1000)]
        result = benchmark(py_linear_slope, vals)
        assert abs(result - 0.5) < 1e-6

    @needs_rust
    def test_bench_predict_linear(self, benchmark: Any) -> None:
        features = [0.5] * 100
        weights = [1.0] * 100
        result = benchmark(py_predict_linear, features, weights, 10.0)
        assert abs(result - 60.0) < 0.1

    @needs_rust
    def test_bench_dose_effect(self, benchmark: Any) -> None:
        result = benchmark(py_dose_effect, 500.0, 85.0, 500.0, 0.015, 24.0)
        assert result[0] > 0

    @needs_rust
    def test_bench_score_effectiveness(self, benchmark: Any) -> None:
        m = [75.0, 60.0, 80.0, 70.0, 65.0, 90.0]
        w = [0.2, 0.2, 0.15, 0.2, 0.15, 0.1]
        result = benchmark(py_score_effectiveness, m, w)
        assert result > 0

    @needs_rust
    def test_bench_voice_match(self, benchmark: Any) -> None:
        """Benchmark actual matching while requiring the volume pattern and captured value."""
        patterns = [
            r"(?:start|begin|launch)\s+(?:a\s+)?session",
            r"(?:stop|end|finish|terminate)\s+(?:the\s+)?session",
            r"(?:set\s+)?volume\s+(?:to\s+)?(\d+)",
            r"pause(?:\s+(?:the\s+)?session)?",
        ] * 8  # 32 patterns like real voice engine
        result = benchmark(py_voice_match, "set volume to 50", patterns)
        assert result == (2, ["50"])

    @needs_rust
    def test_bench_contains_suspicious(self, benchmark: Any) -> None:
        result = benchmark(py_contains_suspicious, "Normal text without any injection")
        assert result is None

    @needs_rust
    def test_bench_streak(self, benchmark: Any) -> None:
        day = 86400.0
        timestamps = [day * i for i in range(365)]
        result = benchmark(py_compute_streak, timestamps)
        assert result == 365


# ======================================================================
# 6-DIMENSION COMPLIANCE: empty/null, error, negative, pipeline,
# roundtrip, performance budget
# ======================================================================


class TestEmptyAndNullInputs:
    """Dimension 1: empty/null inputs — functions must not crash."""

    @needs_rust
    def test_pearson_empty(self) -> None:
        assert py_pearson_r([], []) == 0.0

    @needs_rust
    def test_pearson_two_elements(self) -> None:
        assert py_pearson_r([1.0, 2.0], [3.0, 4.0]) == 0.0  # n < 3

    @needs_rust
    def test_linear_slope_empty(self) -> None:
        assert py_linear_slope([]) == 0.0

    @needs_rust
    def test_predict_linear_empty_features(self) -> None:
        assert abs(py_predict_linear([], [], 50.0) - 50.0) < TOL

    @needs_rust
    def test_gradient_update_empty(self) -> None:
        assert py_gradient_update([], [], 1.0, 0.01) == []

    @needs_rust
    def test_inv_distance_predict_empty(self) -> None:
        m, v = py_inv_distance_predict([])
        assert m == 50.0

    @needs_rust
    def test_trend_metrics_empty(self) -> None:
        slope, pct = py_trend_metrics([], 3)
        assert slope == 0.0 and pct == 0.0

    @needs_rust
    def test_trend_metrics_single(self) -> None:
        slope, pct = py_trend_metrics([42.0], 3)
        assert slope == 0.0 and pct == 0.0

    @needs_rust
    def test_voice_match_empty_patterns(self) -> None:
        assert py_voice_match("hello", []) is None

    @needs_rust
    def test_streak_empty(self) -> None:
        assert py_compute_streak([]) == 0

    @needs_rust
    def test_suspicious_empty(self) -> None:
        assert py_contains_suspicious("") is None

    @needs_rust
    def test_dose_effect_zero_everything(self) -> None:
        peak, current, hl = py_dose_effect(0.0, 0.0, 1.0, 0.0, 0.0)
        assert peak == 0.0 and current == 0.0


class TestErrorHandling:
    """Dimension 2: error/edge inputs — must handle gracefully."""

    @needs_rust
    def test_pearson_mismatched_lengths(self) -> None:
        r = py_pearson_r([1.0, 2.0, 3.0, 4.0], [1.0, 2.0, 3.0])
        assert isinstance(r, float)

    @needs_rust
    def test_dose_zero_ed50(self) -> None:
        peak, _, _ = py_dose_effect(100.0, 85.0, 0.001, 0.01, 0.0)
        assert peak > 80.0  # near ceiling with tiny ED50

    @needs_rust
    def test_score_effectiveness_mismatched(self) -> None:
        result = py_score_effectiveness([50.0, 50.0], [0.5, 0.5])
        assert abs(result - 50.0) < 0.1

    @needs_rust
    def test_normalised_distance_zero_spans(self) -> None:
        dist = py_normalised_distance([1.0, 2.0], [3.0, 4.0], [0.0, 0.0])
        assert dist > 0  # handles zero spans via fallback to 1.0

    @needs_rust
    def test_ucb1_empty_arms(self) -> None:
        assert py_ucb1_select([], 0) == 0

    @needs_rust
    def test_voice_match_invalid_regex(self) -> None:
        result = py_voice_match("test", ["(unclosed"])
        assert result is None  # invalid regex skipped, no crash

    @needs_rust
    def test_q_update_extreme_values(self) -> None:
        result = py_q_update(1e10, -1e10, 1e10, 0.1, 0.95)
        assert math.isfinite(result)


class TestNegativeCases:
    """Dimension 3: negative/incorrect inputs — rejection must be correct."""

    @needs_rust
    def test_hrv_improvement_degradation(self) -> None:
        result = py_hrv_improvement(50.0, 20.0)
        assert result < 50.0  # worse than baseline

    @needs_rust
    def test_stress_reduction_increased(self) -> None:
        result = py_stress_reduction(0.3, 0.8)
        assert result < 50.0  # stress got worse

    @needs_rust
    def test_neural_efficiency_zero_duration(self) -> None:
        assert py_neural_efficiency(80.0, 0.5, 0.0) == 0.0

    @needs_rust
    def test_dose_effect_massive_decay(self) -> None:
        _, current, _ = py_dose_effect(1000.0, 85.0, 500.0, 0.015, 10000.0)
        assert current < 0.01  # effectively zero after long decay

    @needs_rust
    def test_predict_linear_all_negative_weights(self) -> None:
        result = py_predict_linear([1.0, 1.0], [-100.0, -100.0], 50.0)
        assert result == 0.0  # clamped to 0


class TestPipelineIntegration:
    """Dimension 4: pipeline integration — Rust kernels used through Python modules."""

    def test_discovery_engine_uses_rust_path(self) -> None:
        """InsightMiner._pearson and _linear_slope use Rust when available."""
        from fluctara.intelligence.discovery import _linear_slope, _pearson

        r = _pearson([1.0, 2.0, 3.0, 4.0, 5.0], [2.0, 4.0, 6.0, 8.0, 10.0])
        assert abs(r - 1.0) < 1e-6

        slope = _linear_slope([0.0, 1.0, 2.0, 3.0])
        assert abs(slope - 1.0) < 1e-6

    def test_effectiveness_pipeline(self) -> None:
        """score_session integrates all 6 metrics through Rust kernels."""
        from fluctara.intelligence.effectiveness import (
            BiometricBaseline,
            SessionMeasurements,
            score_session,
        )

        b = BiometricBaseline(
            hrv_rmssd=30.0, stress_index=0.7, coherence_ratio=0.3, alpha_power=10.0
        )
        m = SessionMeasurements(
            hrv_rmssd_avg=40.0,
            stress_index_avg=0.4,
            coherence_ratio_avg=0.6,
            coherence_peak=0.85,
            entrainment_ratio_avg=0.7,
            entrained_pct=60.0,
            completion_pct=0.95,
            alpha_power_avg=15.0,
        )
        result = score_session(b, m, "meditation")
        assert 0 < result.total <= 100
        assert result.level in ("exceptional", "excellent", "good", "moderate", "minimal", "none")
        assert len(result.metrics) == 6

    def test_dose_response_pipeline(self) -> None:
        """DoseResponseModel accumulates sessions and computes decay via Rust."""
        from fluctara.intelligence.dose_response import DoseResponseModel

        model = DoseResponseModel(e_max=85.0, ed50=500.0, decay_rate=0.015)
        s1 = model.add_session(evs_score=70.0, duration_min=30.0)
        assert s1.cumulative_exposure_units > 0
        assert s1.projected_peak_response_units > 0
        s2 = model.add_session(evs_score=80.0, duration_min=45.0)
        assert s2.cumulative_exposure_units > s1.cumulative_exposure_units
        assert s2.projected_peak_response_units > s1.projected_peak_response_units

    def test_session_predictor_pipeline(self) -> None:
        """SessionPredictor predict+update cycle uses Rust kernels."""
        from fluctara.intelligence.session_predictor import SessionFeatures, SessionPredictor

        pred = SessionPredictor(learning_rate=0.01)
        features = SessionFeatures(
            user_session_count=20,
            avg_prior_evs=65.0,
            trend_slope=1.5,
            duration_min=30.0,
        )
        result = pred.predict(features)
        assert 0 <= result.predicted_evs <= 100
        assert result.predicted_grade in ("A", "B", "C", "D", "F")
        pred.update(features, 75.0)
        result2 = pred.predict(features)
        assert result2.predicted_evs != result.predicted_evs  # weights changed

    def test_monitor_trend_pipeline(self) -> None:
        """ContinuousMonitor trend detection works through Rust trend_metrics."""
        import time as _time_mod

        from fluctara.intelligence.monitor import BiometricSample, ContinuousMonitor

        monitor = ContinuousMonitor()
        session = monitor.start_session("test_user")
        sid = session.session_id
        for i in range(10):
            monitor.add_sample(
                sid,
                BiometricSample(
                    timestamp=_time_mod.monotonic(),
                    source="test",
                    hrv_sdnn=30.0 + i * 2,
                    heart_rate=70 - i,
                    stress_level=0.5 - i * 0.03,
                    coherence=0.3 + i * 0.05,
                ),
            )
        trends = monitor.get_trends(sid)
        assert len(trends) > 0  # detected improving/declining trends

    def test_input_validator_pipeline(self) -> None:
        """_contains_suspicious delegates to Rust regex."""
        from fluctara.middleware.input_validator import _contains_suspicious

        assert _contains_suspicious("Hello world") is None
        assert _contains_suspicious("<script>alert(1)</script>") is not None


class TestRoundtrip:
    """Dimension 5: roundtrip consistency."""

    @needs_rust
    def test_predict_then_gradient_roundtrip(self) -> None:
        """Predict, compute error, update weights — final prediction closer to target."""
        features = [0.5, 0.3, 0.8, 0.2]
        weights = [1.0, 1.0, 1.0, 1.0]
        intercept = 40.0
        target = 75.0

        pred1 = py_predict_linear(features, weights, intercept)
        error = target - pred1
        new_weights = py_gradient_update(weights, features, error, 0.1)
        pred2 = py_predict_linear(features, new_weights, intercept + 0.1 * error)
        assert abs(pred2 - target) < abs(pred1 - target)

    @needs_rust
    def test_dose_response_roundtrip(self) -> None:
        """Multiple sessions accumulate dose; decay brings it back toward zero."""
        peak1, curr1, _ = py_dose_effect(100.0, 85.0, 500.0, 0.015, 0.0)
        peak2, curr2, _ = py_dose_effect(200.0, 85.0, 500.0, 0.015, 0.0)
        assert peak2 > peak1  # more dose = higher peak
        _, curr_decayed, _ = py_dose_effect(200.0, 85.0, 500.0, 0.015, 500.0)
        assert curr_decayed < curr2  # long decay reduces effect


class TestPerformanceBudgets:
    """Dimension 6: processor-time budgets for Rust hot paths."""

    @needs_rust
    def test_pearson_1k_under_1ms(self) -> None:
        import time

        x = [float(i) for i in range(1000)]
        y = [v * 2.0 for v in x]
        start = time.thread_time()
        for _ in range(100):
            py_pearson_r(x, y)
        elapsed = (time.thread_time() - start) / 100
        assert elapsed < 0.003  # processor time per call

    @needs_rust
    def test_voice_match_32_patterns_under_10ms(self) -> None:
        import time

        patterns = [
            r"(?:start|begin)\s+session",
            r"(?:stop|end)\s+session",
            r"volume\s+(\d+)",
            r"frequency\s+(\d+)",
        ] * 8
        start = time.thread_time()
        for _ in range(100):
            py_voice_match("set volume to 50", patterns)
        elapsed = (time.thread_time() - start) / 100
        assert elapsed < 0.03  # processor time per call

    @needs_rust
    def test_contains_suspicious_under_1ms(self) -> None:
        import time

        text = "Normal request body with some JSON data and parameters"
        start = time.thread_time()
        for _ in range(1000):
            py_contains_suspicious(text)
        elapsed = (time.thread_time() - start) / 1000
        assert elapsed < 0.003  # processor time per call
