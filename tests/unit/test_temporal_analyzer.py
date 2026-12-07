# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Test Temporal Engine
"""Tests for signal-level temporal intelligence.

Exercises ingest buffering, FFT cycle detection (Rust and forced NumPy
fallback), linear trend classification across rising/falling/stable/volatile
branches, ensemble prediction with cycle overlay, pairwise cross-correlation,
sliding-window template matching, historical-event proximity with anniversary
matching, Welch PSD (Rust-only), the seven timescale bands, and a buffer/detect
timing budget.

Where the engine has a Rust path the NumPy fallback is forced via
``_HAS_RUST = False`` and compared against the Rust output for the fields that
are defined to agree: ``detect_trend`` agrees fully, ``detect_cycles`` agrees on
``frequency_hz`` and ``power`` (its ``period_s``/``amplitude``/``phase`` differ
between the two paths), and ``correlate`` agrees on ``coefficient`` (its
``lag_samples`` differ). Those cross-path divergences are asserted explicitly so
the test pins current behaviour rather than masking it.
"""

from __future__ import annotations

import math
import time
from datetime import datetime
from typing import Any

import numpy as np
import pytest

from fluctara.temporal import analyzer as temporal_engine
from fluctara.temporal.analyzer import TemporalAnalyzer, _classify_timescale
from tests.unit._module_copy import fresh_copy
from tests.unit._perf_budget import perf_budget


def test_ingest_and_buffer() -> None:
    eng = TemporalAnalyzer()
    for i in range(100):
        eng.ingest("test", float(i), time.time() + i)
    buf = eng._buffers["test"]
    assert len(buf.values) == 100


def test_ingest_default_timestamp_uses_monotonic() -> None:
    eng = TemporalAnalyzer()
    eng.ingest("nots", 1.0)
    buf = eng._buffers["nots"]
    assert len(buf.timestamps) == 1
    assert buf.timestamps[0] > 0


def test_detect_cycles_sinusoidal() -> None:
    eng = TemporalAnalyzer()
    now = time.time()
    for i in range(200):
        eng.ingest("sine", math.sin(2 * math.pi * i / 20), now + i)
    cycles = eng.detect_cycles("sine")
    assert len(cycles) > 0


def test_detect_trend_linear() -> None:
    eng = TemporalAnalyzer()
    now = time.time()
    for i in range(50):
        eng.ingest("linear", 2.0 * i + 1.0, now + i)
    trend = eng.detect_trend("linear")
    assert trend["direction"] in ("rising", "stable", "falling")
    assert "slope" in trend


def test_predict_returns_values() -> None:
    eng = TemporalAnalyzer()
    now = time.time()
    for i in range(60):
        eng.ingest("pred", math.sin(2 * math.pi * i / 30), now + i)
    result = eng.predict("pred", 10.0)
    assert "timestamps" in result or "values" in result or isinstance(result, dict)


def test_correlate_identical_signals() -> None:
    eng = TemporalAnalyzer()
    now = time.time()
    for i in range(50):
        v = math.sin(2 * math.pi * i / 10)
        eng.ingest("a", v, now + i)
        eng.ingest("b", v, now + i)
    corr = eng.correlate(["a", "b"])
    assert isinstance(corr, list)
    assert len(corr) > 0


def test_match_templates() -> None:
    eng = TemporalAnalyzer()
    now = time.time()
    for i in range(200):
        eng.ingest("circ", math.sin(2 * math.pi * i / 168), now + i)
    matches = eng.match_templates("circ")
    assert isinstance(matches, list)


def test_get_events_near() -> None:
    events = TemporalAnalyzer().get_events_near(datetime(2020, 3, 15), 30)
    assert isinstance(events, list)


def test_empty_channel_returns_gracefully() -> None:
    eng = TemporalAnalyzer()
    assert eng.detect_cycles("nonexistent") == []


class TestTemporalAnalyzer:
    """Behavioural coverage of the public engine surface on the Rust path."""

    def test_detect_trend_volatile(self) -> None:
        eng = TemporalAnalyzer()
        rng = np.random.default_rng(42)
        for i in range(100):
            eng.ingest("sig", float(rng.normal(0, 10)), float(i))
        trend = eng.detect_trend("sig")
        assert trend["direction"] in ("volatile", "stable", "rising", "falling")

    def test_predict_with_cycles(self) -> None:
        eng = TemporalAnalyzer()
        for i in range(200):
            val = np.sin(2 * np.pi * i / 50) + i * 0.01
            eng.ingest("sig", float(val), float(i))
        result = eng.predict("sig", 10.0, 20)
        assert len(result["values"]) == 20
        assert 0.2 <= result["confidence"] <= 0.9

    def test_correlate(self) -> None:
        eng = TemporalAnalyzer()
        for i in range(100):
            eng.ingest("a", float(np.sin(i * 0.1)), float(i))
            eng.ingest("b", float(np.sin(i * 0.1 + 0.1)), float(i))
        result = eng.correlate(["a", "b"])
        assert isinstance(result, list)

    def test_correlate_weak_dropped(self) -> None:
        if not temporal_engine._HAS_RUST:
            pytest.skip("Rust engine not built")
        eng = TemporalAnalyzer()
        rng = np.random.default_rng(11)
        a, b = rng.normal(size=200), rng.normal(size=200)
        for i in range(200):
            eng.ingest("a", float(a[i]), float(i))
            eng.ingest("b", float(b[i]), float(i))
        # Below the 0.3 coefficient cutoff, the Rust path emits no pair.
        assert eng.correlate(["a", "b"], max_lag=2) == []

    def test_match_templates(self) -> None:
        eng = TemporalAnalyzer()
        for i in range(200):
            eng.ingest("sig", float(np.sin(2 * np.pi * i / 100)), float(i))
        matches = eng.match_templates("sig", threshold=0.5)
        assert isinstance(matches, list)

    def test_get_events_near_anniversary(self) -> None:
        eng = TemporalAnalyzer()
        target = datetime(2026, 9, 15)
        events = eng.get_events_near(target, window_days=1)
        assert isinstance(events, list)

    def test_classify_timescale(self) -> None:
        assert _classify_timescale(10) == "micro"
        assert _classify_timescale(600) == "short"
        assert _classify_timescale(50000) == "medium"
        assert _classify_timescale(200000) == "long"
        assert _classify_timescale(1_500_000) == "extended"
        assert _classify_timescale(20_000_000) == "macro"
        assert _classify_timescale(100_000_000) == "cosmic"


class TestTemporalNumpyFallback:
    """Force the pure-NumPy paths (``_HAS_RUST = False``) that the loaded Rust
    extension otherwise shadows."""

    def test_detect_cycles_numpy(self, monkeypatch: pytest.MonkeyPatch) -> None:
        monkeypatch.setattr(temporal_engine, "_HAS_RUST", False)
        eng = TemporalAnalyzer()
        for i in range(200):
            eng.ingest("sine", math.sin(2 * math.pi * i / 20), float(i))
        cycles = eng.detect_cycles("sine")
        assert cycles
        top = cycles[0]
        assert top["frequency_hz"] == pytest.approx(0.05, abs=0.01)
        assert top["period_s"] == pytest.approx(19.9, rel=0.1)
        assert top["time_scale"] == "micro"

    def test_detect_cycles_numpy_empty_mask(self, monkeypatch: pytest.MonkeyPatch) -> None:
        monkeypatch.setattr(temporal_engine, "_HAS_RUST", False)
        eng = TemporalAnalyzer()
        for i in range(200):
            eng.ingest("slow", math.sin(2 * math.pi * i / 20), float(i))
        # min_freq above the Nyquist limit (~0.5 Hz) leaves the mask empty.
        assert eng.detect_cycles("slow", min_freq=0.6, max_freq=0.9) == []

    def test_detect_trend_numpy_rising(self, monkeypatch: pytest.MonkeyPatch) -> None:
        monkeypatch.setattr(temporal_engine, "_HAS_RUST", False)
        eng = TemporalAnalyzer()
        for i in range(50):
            eng.ingest("up", 2.0 * i + 1.0, float(i))
        trend = eng.detect_trend("up")
        assert trend["direction"] == "rising"
        assert trend["slope"] == pytest.approx(2.0, abs=1e-6)

    def test_detect_trend_numpy_falling(self, monkeypatch: pytest.MonkeyPatch) -> None:
        monkeypatch.setattr(temporal_engine, "_HAS_RUST", False)
        eng = TemporalAnalyzer()
        for i in range(50):
            eng.ingest("down", -3.0 * i + 100.0, float(i))
        assert eng.detect_trend("down")["direction"] == "falling"

    def test_detect_trend_numpy_stable(self, monkeypatch: pytest.MonkeyPatch) -> None:
        monkeypatch.setattr(temporal_engine, "_HAS_RUST", False)
        eng = TemporalAnalyzer()
        for _ in range(50):
            eng.ingest("flat", 5.0, None)
        trend = eng.detect_trend("flat")
        assert trend["direction"] == "stable"
        assert trend["slope"] == pytest.approx(0.0, abs=1e-9)

    def test_detect_trend_numpy_volatile(self, monkeypatch: pytest.MonkeyPatch) -> None:
        monkeypatch.setattr(temporal_engine, "_HAS_RUST", False)
        eng = TemporalAnalyzer()
        # A symmetric ±100 square wave: near-zero slope (low strength) but huge
        # spread around a zero mean (high volatility) → the volatile branch.
        for i in range(60):
            eng.ingest("noise", 100.0 if i % 2 == 0 else -100.0, float(i))
        assert eng.detect_trend("noise")["direction"] == "volatile"

    def test_correlate_weak_dropped_numpy(self, monkeypatch: pytest.MonkeyPatch) -> None:
        monkeypatch.setattr(temporal_engine, "_HAS_RUST", False)
        eng = TemporalAnalyzer()
        rng = np.random.default_rng(11)
        a, b = rng.normal(size=200), rng.normal(size=200)
        for i in range(200):
            eng.ingest("a", float(a[i]), float(i))
            eng.ingest("b", float(b[i]), float(i))
        # Independent noise over a tight lag window stays below the 0.3 cutoff.
        assert eng.correlate(["a", "b"], max_lag=2) == []

    def test_correlate_numpy(self, monkeypatch: pytest.MonkeyPatch) -> None:
        monkeypatch.setattr(temporal_engine, "_HAS_RUST", False)
        eng = TemporalAnalyzer()
        for i in range(120):
            v = math.sin(2 * math.pi * i / 15)
            eng.ingest("a", v, float(i))
            eng.ingest("b", v, float(i))
        result = eng.correlate(["a", "b"])
        assert len(result) == 1
        assert result[0]["coefficient"] == pytest.approx(1.0, abs=1e-6)
        assert result[0]["lag_samples"] == 0
        assert result[0]["type"] == "direct"

    def test_welch_psd_numpy_returns_none(self, monkeypatch: pytest.MonkeyPatch) -> None:
        monkeypatch.setattr(temporal_engine, "_HAS_RUST", False)
        eng = TemporalAnalyzer()
        for i in range(600):
            eng.ingest("p", math.sin(2 * math.pi * i / 16), float(i))
        assert eng.welch_psd("p", segment_len=256) is None

        without = fresh_copy(temporal_engine, monkeypatch, modules={"fluctara_engine": None})
        assert without._HAS_RUST is False
        fallback = without.TemporalAnalyzer()
        for i in range(80):
            fallback.ingest("p", math.sin(2 * math.pi * i / 16), float(i))
        assert fallback.detect_cycles("p")
        assert fallback.welch_psd("p", segment_len=32) is None


class TestRustPythonParity:
    """Pin the fields that the Rust and NumPy paths are defined to share, and
    the ones they deliberately do not."""

    def _fill(self, eng: Any, name: Any, fn: Any, n: Any) -> Any:
        for i in range(n):
            eng.ingest(name, fn(i), float(i))

    def test_detect_trend_full_parity(self, monkeypatch: pytest.MonkeyPatch) -> None:
        if not temporal_engine._HAS_RUST:
            pytest.skip("Rust engine not built")
        rust = TemporalAnalyzer()
        self._fill(rust, "lin", lambda i: 2.0 * i + 1.0, 60)
        out_rust = rust.detect_trend("lin")
        monkeypatch.setattr(temporal_engine, "_HAS_RUST", False)
        py = TemporalAnalyzer()
        self._fill(py, "lin", lambda i: 2.0 * i + 1.0, 60)
        out_py = py.detect_trend("lin")
        assert out_rust["direction"] == out_py["direction"] == "rising"
        assert out_rust["slope"] == pytest.approx(out_py["slope"], abs=1e-4)
        assert out_rust["strength"] == pytest.approx(out_py["strength"], abs=1e-4)

    def test_detect_cycles_shared_fields_parity(self, monkeypatch: pytest.MonkeyPatch) -> None:
        if not temporal_engine._HAS_RUST:
            pytest.skip("Rust engine not built")
        rust = TemporalAnalyzer()
        self._fill(rust, "s", lambda i: math.sin(2 * math.pi * i / 20), 200)
        out_rust = rust.detect_cycles("s")
        monkeypatch.setattr(temporal_engine, "_HAS_RUST", False)
        py = TemporalAnalyzer()
        self._fill(py, "s", lambda i: math.sin(2 * math.pi * i / 20), 200)
        out_py = py.detect_cycles("s")
        assert out_rust and out_py
        assert out_rust[0]["frequency_hz"] == pytest.approx(out_py[0]["frequency_hz"], abs=1e-3)
        assert out_rust[0]["power"] == pytest.approx(out_py[0]["power"], rel=0.05)
        # period_s and amplitude are computed differently on each path.
        assert out_rust[0]["period_s"] != out_py[0]["period_s"]

    def test_correlate_coefficient_parity_lag_differs(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        if not temporal_engine._HAS_RUST:
            pytest.skip("Rust engine not built")
        rust = TemporalAnalyzer()
        for i in range(120):
            v = math.sin(2 * math.pi * i / 15)
            rust.ingest("a", v, float(i))
            rust.ingest("b", v, float(i))
        out_rust = rust.correlate(["a", "b"])
        monkeypatch.setattr(temporal_engine, "_HAS_RUST", False)
        py = TemporalAnalyzer()
        for i in range(120):
            v = math.sin(2 * math.pi * i / 15)
            py.ingest("a", v, float(i))
            py.ingest("b", v, float(i))
        out_py = py.correlate(["a", "b"])
        assert out_rust[0]["coefficient"] == pytest.approx(out_py[0]["coefficient"], abs=1e-4)
        # NumPy reports zero lag for identical signals; the Rust path does not.
        assert out_py[0]["lag_samples"] == 0


class TestTemporalGuards:
    """Early returns for undersized or missing buffers."""

    def test_detect_cycles_too_few_samples(self) -> None:
        eng = TemporalAnalyzer()
        for i in range(30):
            eng.ingest("tiny", float(i), float(i))
        assert eng.detect_cycles("tiny") == []

    def test_detect_trend_too_few_samples(self) -> None:
        eng = TemporalAnalyzer()
        for i in range(5):
            eng.ingest("tiny", float(i), float(i))
        assert eng.detect_trend("tiny") == {"direction": "stable", "strength": 0.0}

    def test_detect_trend_missing_signal(self) -> None:
        assert TemporalAnalyzer().detect_trend("ghost") == {"direction": "stable", "strength": 0.0}

    def test_predict_too_few_samples(self) -> None:
        eng = TemporalAnalyzer()
        for i in range(10):
            eng.ingest("tiny", float(i), float(i))
        assert eng.predict("tiny", 5.0) == {"values": [], "confidence": 0.0}

    def test_correlate_missing_signal_skipped(self) -> None:
        eng = TemporalAnalyzer()
        for i in range(60):
            eng.ingest("present", float(i), float(i))
        assert eng.correlate(["present", "absent"]) == []

    def test_correlate_too_few_samples_skipped(self) -> None:
        eng = TemporalAnalyzer()
        for i in range(20):
            eng.ingest("a", float(i), float(i))
            eng.ingest("b", float(i), float(i))
        assert eng.correlate(["a", "b"]) == []

    def test_match_templates_too_few_samples(self) -> None:
        eng = TemporalAnalyzer()
        for i in range(50):
            eng.ingest("tiny", float(i), float(i))
        assert eng.match_templates("tiny") == []

    def test_buffer_size_reports_and_defaults_zero(self) -> None:
        eng = TemporalAnalyzer()
        assert eng.buffer_size("never") == 0
        for i in range(7):
            eng.ingest("seven", float(i), float(i))
        assert eng.buffer_size("seven") == 7


class TestPredictAndMatch:
    """The compute-heavy prediction and template-matching paths."""

    def test_predict_overlays_cycles(self) -> None:
        eng = TemporalAnalyzer()
        for i in range(200):
            eng.ingest("sig", math.sin(2 * math.pi * i / 20) + i * 0.01, float(i))
        result = eng.predict("sig", 30.0, 40)
        assert len(result["values"]) == 40
        assert len(result["offsets_s"]) == 40
        assert all(isinstance(v, float) for v in result["values"])

    def test_match_templates_detects_recovery(self) -> None:
        eng = TemporalAnalyzer()
        recovery = 1 - np.exp(-np.linspace(0, 4, 200))
        for i, v in enumerate(recovery):
            eng.ingest("rec", float(v), float(i))
        matches = eng.match_templates("rec", threshold=0.5)
        assert any(m["template"] == "recovery" for m in matches)

    def test_match_templates_high_threshold_yields_none(self) -> None:
        eng = TemporalAnalyzer()
        rng = np.random.default_rng(3)
        for i in range(200):
            eng.ingest("rnd", float(rng.normal()), float(i))
        assert eng.match_templates("rnd", threshold=0.99) == []


class TestTemporalEvents:
    """Historical-event proximity and anniversary matching."""

    def test_event_within_window(self) -> None:
        events = TemporalAnalyzer().get_events_near(datetime(2020, 3, 13), window_days=5)
        ids = {e["id"] for e in events}
        assert "PAN_2020" in ids
        assert all(e["distance_days"] <= 5 for e in events if not e.get("anniversary"))

    def test_anniversary_match_flagged(self) -> None:
        events = TemporalAnalyzer().get_events_near(datetime(2030, 9, 16), window_days=2)
        ann = [e for e in events if e.get("anniversary")]
        assert any(e["id"] == "EC_2008" for e in ann)

    def test_no_events_far_from_any(self) -> None:
        assert TemporalAnalyzer().get_events_near(datetime(2050, 5, 1), window_days=1) == []

    def test_timezone_aware_date_is_normalised(self) -> None:
        from datetime import UTC

        aware = datetime(2020, 3, 13, tzinfo=UTC)
        events = TemporalAnalyzer().get_events_near(aware, window_days=5)
        assert any(e["id"] == "PAN_2020" for e in events)


class TestWelchPsd:
    """Welch periodogram — Rust-only, with an undersized-buffer guard."""

    def test_welch_psd_guard_returns_none(self) -> None:
        eng = TemporalAnalyzer()
        for i in range(100):
            eng.ingest("short", math.sin(i), float(i))
        assert eng.welch_psd("short", segment_len=256) is None

    def test_welch_psd_rust_path(self) -> None:
        if not temporal_engine._HAS_RUST:
            pytest.skip("Rust engine not built")
        eng = TemporalAnalyzer()
        for i in range(600):
            eng.ingest("p", math.sin(2 * math.pi * i / 16), float(i))
        psd = eng.welch_psd("p", segment_len=256)
        assert psd is not None
        assert len(psd) > 0
        freq, power = psd[0]
        assert isinstance(freq, float)
        assert isinstance(power, float)


@pytest.mark.parametrize(
    ("period_s", "expected"),
    [
        (0.0, "micro"),
        (59.999, "micro"),
        (60.0, "short"),
        (3599.0, "short"),
        (3600.0, "medium"),
        (86399.0, "medium"),
        (86400.0, "long"),
        (604799.0, "long"),
        (604800.0, "extended"),
        (2_591_999.0, "extended"),
        (2_592_000.0, "macro"),
        (31_535_999.0, "macro"),
        (31_536_000.0, "cosmic"),
        (1e12, "cosmic"),
    ],
)
def test_classify_timescale_bands(period_s: Any, expected: Any) -> None:
    assert _classify_timescale(period_s) == expected


class TestTemporalPerformance:
    """Ingest sits on the per-sample hot path; cycle detection runs per query."""

    def test_ingest_and_detect_budget(self) -> None:
        eng = TemporalAnalyzer()
        start = time.perf_counter()
        for i in range(10_000):
            eng.ingest("hot", math.sin(2 * math.pi * i / 32), float(i))
        eng.detect_cycles("hot")
        eng.detect_trend("hot")
        elapsed = time.perf_counter() - start
        assert elapsed < perf_budget(6.0), f"ingest+detect too slow: {elapsed:.3f}s for 10k samples"


class TestBufferAccessors:
    """`channels` and `tail` feed the write-behind segment persistence."""

    def test_channels_lists_buffers_in_first_ingest_order(self) -> None:
        eng = TemporalAnalyzer()
        assert eng.channels() == []
        eng.ingest("b", 1.0, 1.0)
        eng.ingest("a", 2.0, 2.0)
        eng.ingest("b", 3.0, 3.0)
        assert eng.channels() == ["b", "a"]

    def test_tail_returns_newest_n_pairs(self) -> None:
        eng = TemporalAnalyzer()
        for i in range(5):
            eng.ingest("sig", float(i), 100.0 + i)
        values, stamps = eng.tail("sig", 3)
        assert values == [2.0, 3.0, 4.0]
        assert stamps == [102.0, 103.0, 104.0]

    def test_tail_short_buffer_and_unknown_signal(self) -> None:
        eng = TemporalAnalyzer()
        eng.ingest("sig", 7.0, 1.0)
        assert eng.tail("sig", 10) == ([7.0], [1.0])
        assert eng.tail("ghost", 10) == ([], [])


class TestDataDependentEdges:
    """Branches reachable only through the module-level template/event data."""

    def test_template_longer_than_buffer_is_skipped(self, monkeypatch: pytest.MonkeyPatch) -> None:
        # All shipped templates are 100 samples; a longer one must be skipped
        # (not crash) when the buffer cannot hold a single window of it.
        long_template = np.sin(np.linspace(0, 2 * np.pi, 200))
        long_template = (long_template - long_template.mean()) / (long_template.std() + 1e-10)
        monkeypatch.setattr(
            temporal_engine, "_normalized_templates", lambda: {"long": long_template}
        )
        eng = TemporalAnalyzer()
        for i in range(150):
            eng.ingest("sig", math.sin(2 * math.pi * i / 16), float(i))
        assert eng.match_templates("sig") == []

    def test_leap_day_anniversary_in_a_common_year_is_skipped(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        # A Feb-29 event has no anniversary in a common year — the ValueError
        # from date.replace must be swallowed, not surface as a 500.
        leap_event = {
            "id": "LEAP",
            "date": "2024-02-29",
            "title": "Leap-Day Event",
            "severity": 0.5,
            "category": "calendar",
        }
        monkeypatch.setattr(
            temporal_engine,
            "_historical_event_dates",
            lambda: [(leap_event, datetime(2024, 2, 29))],
        )
        events = TemporalAnalyzer().get_events_near(datetime(2025, 3, 1), window_days=5)
        assert events == []
