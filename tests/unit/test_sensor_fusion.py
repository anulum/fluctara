# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Test Sensor Fusion
"""Exercise sensor fusion in the installed runtime and a separate Python-only process.

Check the complete result of each scenario, including agreement, confidence
and rejected inputs, against the result from an engine-free installation.
"""

from __future__ import annotations

import json
import time
from dataclasses import asdict
from importlib.util import find_spec

import pytest

from fluctara.intelligence import sensor_fusion as fusion_module
from fluctara.intelligence.sensor_fusion import FusedReading, SensorReading, SignatureAggregator
from tests.device_python import device_path_without_engine, run_device_python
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


def _fusion_cases() -> dict[str, FusedReading]:
    """Collect the same public results for either installation."""
    agg = SignatureAggregator()
    polar = SensorReading("polar", "heart_rate", 72.0)
    return {
        "weighted": agg.fuse_single(
            "heart_rate", [polar, SensorReading("apple_watch", "heart_rate", 74.0)]
        ),
        "outlier": SignatureAggregator(outlier_z=1.5).fuse_single(
            "heart_rate",
            [
                polar,
                SensorReading("apple_watch", "heart_rate", 73.0),
                SensorReading("garmin", "heart_rate", 71.5),
                SensorReading("fitbit", "heart_rate", 200.0),
            ],
        ),
        "recovery": SignatureAggregator(outlier_z=0.001).fuse_single(
            "heart_rate", [polar, SensorReading("apple_watch", "heart_rate", 100.0)]
        ),
        "agreement": agg.fuse_single(
            "hr",
            [SensorReading(device, "hr", 72.0) for device in ("polar", "garmin", "apple_watch")],
        ),
        "cap": agg.fuse_single("heart_rate", [polar] * 4),
        "parity": agg.fuse_single(
            "hr",
            [
                SensorReading("polar", "hr", 72.0),
                SensorReading("apple_watch", "hr", 73.0),
                SensorReading("garmin", "hr", 71.0),
            ],
        ),
    }


@pytest.fixture(scope="module")
def python_fusion(tmp_path_factory: pytest.TempPathFactory) -> dict[str, FusedReading]:
    """Run all fallback inputs in one clean interpreter, independently of the host engine."""
    folder = tmp_path_factory.mktemp("fusion")
    result = run_device_python(__file__, pythonpath=device_path_without_engine(folder))
    return {key: FusedReading(**data) for key, data in json.loads(result.stdout).items()}


class TestNumpyFallback:
    """Pure-Python weighted fusion and outlier handling."""

    def test_weighted_fusion(self, python_fusion: dict[str, FusedReading]) -> None:
        """Weight both readings by the device priors in a Python-only installation."""
        fused = python_fusion["weighted"]
        assert fused.metric == "heart_rate"
        assert fused.value == round((72 * 0.95 + 74 * 0.85) / 1.80, 4)
        assert fused.source_count == 2
        assert fused.outliers_rejected == 0
        assert 0.0 <= fused.device_agreement <= 1.0

    def test_outlier_rejected(self, python_fusion: dict[str, FusedReading]) -> None:
        """Reject the extreme measurement and recompute the weighted result."""
        fused = python_fusion["outlier"]
        assert fused.outliers_rejected == 1
        assert fused.source_count == 3
        assert fused.value == round((72 * 0.95 + 73 * 0.85 + 71.5 * 0.80) / 2.60, 4)

    def test_all_outliers_recovery(self, python_fusion: dict[str, FusedReading]) -> None:
        """Recover both readings when the threshold would exclude every source."""
        fused = python_fusion["recovery"]
        assert fused.source_count == 2
        assert fused.outliers_rejected == 0
        assert fused.value == round((72 * 0.95 + 100 * 0.85) / 1.80, 4)

    def test_confidence_capped(self, python_fusion: dict[str, FusedReading]) -> None:
        """Check confidence below the ceiling and with a bonus that exceeds it."""
        assert python_fusion["agreement"].device_agreement == 1.0
        assert python_fusion["agreement"].confidence == 0.927
        assert python_fusion["cap"].confidence == 0.99


class TestRustPythonParity:
    """Parity between the compiled Rust fusion kernel and Python fallback."""

    def test_fused_value_parity(self, python_fusion: dict[str, FusedReading]) -> None:
        """Compare every field on weighted, filtered, recovered and outlier-free readings."""
        if not fusion_module._HAS_RUST:
            pytest.skip("Rust engine not built")
        compiled = _fusion_cases()
        assert compiled["parity"].source_count == 3
        assert compiled["parity"].outliers_rejected == 0
        assert compiled == python_fusion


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
        start = time.thread_time()
        for _ in range(20_000):
            agg.fuse_single("hr", readings)
        elapsed = time.thread_time() - start
        assert elapsed < perf_budget(6.0), f"sensor fusion too slow: {elapsed:.3f}s"


if __name__ == "__main__":
    assert find_spec("fluctara_engine") is None
    assert not fusion_module._HAS_RUST
    print(json.dumps({key: asdict(value) for key, value in _fusion_cases().items()}))
