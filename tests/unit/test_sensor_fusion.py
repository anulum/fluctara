# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Test Sensor Fusion
"""Tests for the multi-sensor biometric signature aggregator.

Covers device reliability priors, single-reading and empty-group handling,
grouping by metric, the Rust-backed multi-device fusion, and the forced
NumPy fallback including weighted averaging, outlier rejection, the
all-rejected recovery, agreement and confidence, with a Rust↔NumPy value
parity check and a fusion timing budget.

The fused value agrees between the two paths on outlier-free input; the
confidence and agreement heuristics differ, so only the value is asserted
for parity.
"""

from __future__ import annotations

import time

import pytest

from fluctara.intelligence import sensor_fusion as fusion_module
from fluctara.intelligence.sensor_fusion import SensorReading, SignatureAggregator
from tests.unit._module_copy import fresh_copy
from tests.unit._perf_budget import perf_budget


class TestSignatureAggregator:
    """Device confidence priors, empty/single groups, and metric sorting."""

    def test_device_confidence(self) -> None:
        """Known devices resolve case-insensitively and unknown devices fall back to generic."""
        agg = SignatureAggregator()
        assert agg.device_confidence("polar") == 0.95
        assert agg.device_confidence("POLAR") == 0.95
        assert agg.device_confidence("unknown-device") == 0.50

    def test_empty_group(self) -> None:
        """An empty reading group returns zero value and zero source count."""
        fused = SignatureAggregator().fuse_single("hr", [])
        assert fused.value == 0.0
        assert fused.source_count == 0

    def test_single_reading_uses_device_prior(self) -> None:
        """A single reading without reported confidence uses its device prior."""
        agg = SignatureAggregator()
        fused = agg.fuse([SensorReading("polar", "heart_rate", 72.0)])[0]
        assert fused.source_count == 1
        assert fused.confidence == 0.95

    def test_single_reading_uses_reported_confidence(self) -> None:
        """A single reading with explicit confidence preserves that confidence."""
        agg = SignatureAggregator()
        fused = agg.fuse_single("hr", [SensorReading("polar", "hr", 72.0, confidence=0.6)])
        assert fused.confidence == 0.6

    def test_fuse_groups_by_metric_sorted(self) -> None:
        """Multiple metrics are grouped and returned in alphabetical metric order."""
        agg = SignatureAggregator()
        fused = agg.fuse(
            [
                SensorReading("polar", "hrv", 50.0),
                SensorReading("apple_watch", "heart_rate", 72.0),
            ]
        )
        assert [f.metric for f in fused] == ["heart_rate", "hrv"]


class TestRustPath:
    """Native compiled weighted fusion kernel behaviour."""

    def test_multi_device_fusion_rust(self) -> None:
        """The compiled fusion kernel combines multi-device readings within their span."""
        if not fusion_module._HAS_RUST:
            pytest.skip("Rust engine not built")
        agg = SignatureAggregator()
        fused = agg.fuse_single(
            "heart_rate",
            [
                SensorReading("polar", "heart_rate", 72.0),
                SensorReading("apple_watch", "heart_rate", 73.0),
            ],
        )
        assert fused.source_count >= 1
        assert 71.0 <= fused.value <= 74.0


class TestNumpyFallback:
    """Pure-Python weighted fusion fallback and outlier handling."""

    def test_weighted_fusion(self, monkeypatch: pytest.MonkeyPatch) -> None:
        """Weighted fusion works both with forced fallback and absent compiled engine."""
        monkeypatch.setattr(fusion_module, "_HAS_RUST", False)
        agg = SignatureAggregator()
        fused = agg.fuse_single(
            "heart_rate",
            [
                SensorReading("polar", "heart_rate", 72.0),
                SensorReading("apple_watch", "heart_rate", 74.0),
            ],
        )
        assert 72.0 <= fused.value <= 74.0
        assert fused.source_count == 2
        assert 0.0 <= fused.device_agreement <= 1.0

        without = fresh_copy(fusion_module, monkeypatch, modules={"fluctara_engine": None})
        assert without._HAS_RUST is False
        fused_without = without.SignatureAggregator().fuse_single(
            "heart_rate",
            [
                without.SensorReading("polar", "heart_rate", 72.0),
                without.SensorReading("apple_watch", "heart_rate", 74.0),
            ],
        )
        assert fused_without.value == fused.value

    def test_outlier_rejected(self, monkeypatch: pytest.MonkeyPatch) -> None:
        """Extreme readings exceeding outlier_z standard deviations are rejected."""
        monkeypatch.setattr(fusion_module, "_HAS_RUST", False)
        agg = SignatureAggregator(outlier_z=1.5)
        fused = agg.fuse_single(
            "heart_rate",
            [
                SensorReading("polar", "heart_rate", 72.0),
                SensorReading("apple_watch", "heart_rate", 73.0),
                SensorReading("garmin", "heart_rate", 71.5),
                SensorReading("fitbit", "heart_rate", 200.0),
            ],
        )
        assert fused.outliers_rejected >= 1
        assert fused.value < 100.0

    def test_all_outliers_recovery(self, monkeypatch: pytest.MonkeyPatch) -> None:
        """When every reading is flagged as an outlier, all readings are retained."""
        monkeypatch.setattr(fusion_module, "_HAS_RUST", False)
        agg = SignatureAggregator(outlier_z=0.001)
        fused = agg.fuse_single(
            "heart_rate",
            [
                SensorReading("polar", "heart_rate", 72.0),
                SensorReading("apple_watch", "heart_rate", 100.0),
            ],
        )
        # Every reading flagged → fall back to keeping all, zero rejected.
        assert fused.source_count == 2
        assert fused.outliers_rejected == 0

    def test_confidence_capped(self, monkeypatch: pytest.MonkeyPatch) -> None:
        """Multi-device fusion confidence stays capped at 0.99."""
        monkeypatch.setattr(fusion_module, "_HAS_RUST", False)
        agg = SignatureAggregator()
        readings = [SensorReading(d, "hr", 72.0) for d in ("polar", "garmin", "apple_watch")]
        fused = agg.fuse_single("hr", readings)
        assert fused.confidence <= 0.99


class TestRustPythonParity:
    """Parity between the compiled Rust fusion kernel and Python fallback."""

    def test_fused_value_parity(self, monkeypatch: pytest.MonkeyPatch) -> None:
        """Rust and Python paths agree on the fused value for outlier-free readings."""
        if not fusion_module._HAS_RUST:
            pytest.skip("Rust engine not built")
        readings = [
            SensorReading("polar", "hr", 72.0),
            SensorReading("apple_watch", "hr", 73.0),
            SensorReading("garmin", "hr", 71.0),
        ]
        rust = SignatureAggregator().fuse_single("hr", readings).value
        monkeypatch.setattr(fusion_module, "_HAS_RUST", False)
        py = SignatureAggregator().fuse_single("hr", readings).value
        assert rust == pytest.approx(py, rel=0.02)


class TestSensorFusionPerformance:
    """Fusion runs on every multi-device biometric tick."""

    def test_fuse_budget(self) -> None:
        """Twenty thousand multi-device fusions complete inside the timing budget."""
        agg = SignatureAggregator()
        readings = [
            SensorReading("polar", "hr", 72.0),
            SensorReading("apple_watch", "hr", 73.0),
            SensorReading("garmin", "hr", 71.0),
        ]
        start = time.perf_counter()
        for _ in range(20_000):
            agg.fuse_single("hr", readings)
        elapsed = time.perf_counter() - start
        assert elapsed < perf_budget(6.0), f"sensor fusion too slow: {elapsed:.3f}s"
