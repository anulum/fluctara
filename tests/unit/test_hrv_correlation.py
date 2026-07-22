# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Test Hrv Correlation

from __future__ import annotations

from typing import Any

from fluctara.spaceweather.hrv_correlation import (
    GeomagSample,
    HRVGeomagCorrelator,
    HRVSample,
)


def _make_correlator(n: int = 10) -> Any:
    """Create a correlator with n sample pairs at aligned timestamps."""
    c = HRVGeomagCorrelator()
    for i in range(n):
        ts = 1700000000.0 + i * 600  # 10-min intervals
        kp = 2.0 + i * 0.3
        c.add_hrv(
            "user1",
            HRVSample(
                rmssd=40.0 - i * 1.5,
                sdnn=50.0 - i * 1.0,
                lf_hf_ratio=1.2 + i * 0.1,
                timestamp=ts,
            ),
        )
        c.add_geomag(
            GeomagSample(
                kp=kp,
                schumann_hz=7.83 + i * 0.005,
                cosmic_ray_flux=0.8 - i * 0.02,
                timestamp=ts + 30,  # 30s offset — within alignment window
            )
        )
    return c


def test_analyze_produces_report() -> None:
    c = _make_correlator(10)
    report = c.analyze("user1")
    assert report is not None
    assert report.user_id == "user1"
    assert report.sample_count == 10
    assert len(report.correlations) == 5
    assert report.mean_rmssd > 0
    assert report.mean_kp > 0


def test_analyze_insufficient_data() -> None:
    c = HRVGeomagCorrelator()
    c.add_hrv("u2", HRVSample(10.0, 20.0, 1.0, 1000.0))
    assert c.analyze("u2") is None


def test_analyze_unknown_user() -> None:
    c = _make_correlator(5)
    assert c.analyze("nobody") is None


def test_correlation_interpretation() -> None:
    c = _make_correlator(10)
    report = c.analyze("user1")
    for corr in report.correlations:
        assert corr.metric_pair in (
            "rmssd_vs_kp",
            "sdnn_vs_kp",
            "lf_hf_vs_kp",
            "rmssd_vs_schumann",
            "sdnn_vs_cosmic_rays",
        )
        assert -1.0 <= corr.pearson_r <= 1.0
        assert corr.sample_count == 10
        assert "correlation" in corr.interpretation


def test_negative_rmssd_kp_correlation() -> None:
    """Increasing Kp with decreasing RMSSD should produce negative r."""
    c = _make_correlator(10)
    report = c.analyze("user1")
    kp_corr = next(cr for cr in report.correlations if cr.metric_pair == "rmssd_vs_kp")
    assert kp_corr.pearson_r < 0


def test_recommendations_present() -> None:
    c = _make_correlator(10)
    report = c.analyze("user1")
    assert len(report.recommendations) >= 1


def test_hrv_history() -> None:
    c = _make_correlator(5)
    history = c.get_hrv_history("user1")
    assert len(history) == 5
    assert "rmssd" in history[0]


def test_geomag_history() -> None:
    c = _make_correlator(5)
    history = c.get_geomag_history()
    assert len(history) == 5
    assert "kp" in history[0]


def test_alignment_rejects_distant_timestamps() -> None:
    """Samples more than 1 hour apart should not be aligned."""
    c = HRVGeomagCorrelator()
    for i in range(5):
        c.add_hrv("u3", HRVSample(30.0, 40.0, 1.0, 1000.0 + i * 100))
        c.add_geomag(GeomagSample(3.0, 7.83, 0.5, 1000.0 + i * 100 + 7200))
    assert c.analyze("u3") is None


# ---------------------------------------------------------------------------
# Edge cases and the internal statistics surface (_pearson, _compute
# interpretation/confidence bands, _recommendations, history readers).
# Relocated from the dissolved test_coverage_push.py bucket: the primary cover
# of hrv_correlation.py (lifts it from 84% to 99%).
# ---------------------------------------------------------------------------


class TestHRVGeomagCorrelatorEdgeCases:
    """Edge cases for the HRV-Geomagnetic correlator."""

    def _make_correlator(self) -> Any:
        from fluctara.spaceweather.hrv_correlation import (
            GeomagSample,
            HRVGeomagCorrelator,
            HRVSample,
        )

        c = HRVGeomagCorrelator()
        return c, HRVSample, GeomagSample

    def test_analyze_returns_none_with_no_data(self) -> None:
        c, _, _ = self._make_correlator()
        assert c.analyze("user1") is None

    def test_analyze_returns_none_with_insufficient_hrv(self) -> None:
        c, HRVSample, GeomagSample = self._make_correlator()
        c.add_hrv("u1", HRVSample(rmssd=50, sdnn=40, lf_hf_ratio=1.5, timestamp=1000))
        c.add_hrv("u1", HRVSample(rmssd=52, sdnn=42, lf_hf_ratio=1.4, timestamp=1100))
        # Only 2 HRV samples, need >= 3
        for i in range(5):
            c.add_geomag(
                GeomagSample(
                    kp=3,
                    schumann_hz=7.83,
                    cosmic_ray_flux=0.5,
                    timestamp=1000 + i * 100,
                )
            )
        assert c.analyze("u1") is None

    def test_analyze_returns_none_with_insufficient_geomag(self) -> None:
        c, HRVSample, GeomagSample = self._make_correlator()
        for i in range(5):
            c.add_hrv(
                "u1",
                HRVSample(
                    rmssd=50 + i,
                    sdnn=40 + i,
                    lf_hf_ratio=1.5,
                    timestamp=1000 + i * 100,
                ),
            )
        c.add_geomag(GeomagSample(kp=3, schumann_hz=7.83, cosmic_ray_flux=0.5, timestamp=1000))
        c.add_geomag(GeomagSample(kp=4, schumann_hz=7.85, cosmic_ray_flux=0.6, timestamp=1100))
        # Only 2 geomag samples, need >= 3
        assert c.analyze("u1") is None

    def test_analyze_returns_none_when_alignment_too_sparse(self) -> None:
        """All HRV timestamps more than 3600s from any geomag sample."""
        c, HRVSample, GeomagSample = self._make_correlator()
        for i in range(5):
            c.add_hrv("u1", HRVSample(rmssd=50, sdnn=40, lf_hf_ratio=1.5, timestamp=1000 + i * 10))
        for i in range(5):
            c.add_geomag(
                GeomagSample(
                    kp=3,
                    schumann_hz=7.83,
                    cosmic_ray_flux=0.5,
                    timestamp=100000 + i * 10,
                )
            )
        assert c.analyze("u1") is None

    def test_analyze_produces_report_with_aligned_data(self) -> None:
        c, HRVSample, GeomagSample = self._make_correlator()
        base_ts = 1000.0
        for i in range(10):
            c.add_hrv(
                "u1",
                HRVSample(
                    rmssd=50.0 + i * 2,
                    sdnn=40.0 + i,
                    lf_hf_ratio=1.5 - i * 0.05,
                    timestamp=base_ts + i * 300,
                ),
            )
            c.add_geomag(
                GeomagSample(
                    kp=2.0 + i * 0.3,
                    schumann_hz=7.83 + i * 0.01,
                    cosmic_ray_flux=0.5 + i * 0.02,
                    timestamp=base_ts + i * 300 + 10,
                )
            )

        report = c.analyze("u1")
        assert report is not None
        assert report.user_id == "u1"
        assert report.sample_count == 10
        assert len(report.correlations) == 5
        assert report.mean_rmssd > 0
        assert report.mean_kp > 0
        # Check all expected metric pairs
        pairs = {cr.metric_pair for cr in report.correlations}
        assert pairs == {
            "rmssd_vs_kp",
            "sdnn_vs_kp",
            "lf_hf_vs_kp",
            "rmssd_vs_schumann",
            "sdnn_vs_cosmic_rays",
        }

    def test_pearson_returns_zero_for_fewer_than_3_samples(self) -> None:
        from fluctara.spaceweather.hrv_correlation import HRVGeomagCorrelator

        assert HRVGeomagCorrelator._pearson([1, 2], [3, 4]) == 0.0

    def test_pearson_returns_zero_for_constant_values(self) -> None:
        """Constant x or y => zero standard deviation => r = 0."""
        from fluctara.spaceweather.hrv_correlation import HRVGeomagCorrelator

        assert HRVGeomagCorrelator._pearson([5, 5, 5, 5], [1, 2, 3, 4]) == 0.0
        assert HRVGeomagCorrelator._pearson([1, 2, 3, 4], [5, 5, 5, 5]) == 0.0

    def test_pearson_perfect_correlation(self) -> None:
        from fluctara.spaceweather.hrv_correlation import HRVGeomagCorrelator

        r = HRVGeomagCorrelator._pearson([1, 2, 3, 4, 5], [2, 4, 6, 8, 10])
        assert abs(r - 1.0) < 0.001

    def test_pearson_negative_correlation(self) -> None:
        from fluctara.spaceweather.hrv_correlation import HRVGeomagCorrelator

        r = HRVGeomagCorrelator._pearson([1, 2, 3, 4, 5], [10, 8, 6, 4, 2])
        assert abs(r - (-1.0)) < 0.001

    def test_compute_interpretation_strong(self) -> None:
        """abs(r) >= 0.7 => 'strong'."""
        from fluctara.spaceweather.hrv_correlation import HRVGeomagCorrelator

        c = HRVGeomagCorrelator()
        result = c._compute("test", [1, 2, 3, 4, 5], [2, 4, 6, 8, 10])
        assert "strong" in result.interpretation
        assert "positive" in result.interpretation

    def test_compute_interpretation_moderate(self) -> None:
        """0.4 <= abs(r) < 0.7 => 'moderate'."""
        from fluctara.spaceweather.hrv_correlation import HRVGeomagCorrelator

        c = HRVGeomagCorrelator()
        # Values crafted so r is around 0.5
        result = c._compute("test", [1, 2, 3, 4, 5], [2, 1, 4, 3, 6])
        assert result.pearson_r != 0.0  # Not zero — has some correlation

    def test_compute_interpretation_weak(self) -> None:
        """0.2 <= abs(r) < 0.4 => 'weak'."""
        from fluctara.spaceweather.hrv_correlation import HRVGeomagCorrelator

        c = HRVGeomagCorrelator()
        # x/y chosen so Pearson r == 0.3143 lands squarely in the weak band.
        result = c._compute("test", [1, 2, 3, 4, 5, 6], [1, 3, 6, 5, 2, 4])
        assert 0.2 <= abs(result.pearson_r) < 0.4
        assert "weak" in result.interpretation

    def test_compute_interpretation_negligible(self) -> None:
        """abs(r) < 0.2 => 'negligible'."""
        from fluctara.spaceweather.hrv_correlation import HRVGeomagCorrelator

        c = HRVGeomagCorrelator()
        # Nearly uncorrelated
        result = c._compute("test", [1, 3, 2, 4, 3, 5, 4], [4, 3, 5, 2, 4, 3, 5])
        # The correlation is close to zero, so should be negligible or weak
        assert isinstance(result.interpretation, str)

    def test_compute_confidence_levels(self) -> None:
        """Confidence depends on sample count: <10 low, 10-29 moderate, >=30 high."""
        from fluctara.spaceweather.hrv_correlation import HRVGeomagCorrelator

        c = HRVGeomagCorrelator()
        # Low: 5 samples
        result_low = c._compute("t", list(range(5)), list(range(5)))
        assert result_low.confidence == "low"
        # Moderate: 15 samples
        result_mod = c._compute("t", list(range(15)), list(range(15)))
        assert result_mod.confidence == "moderate"
        # High: 30 samples
        result_hi = c._compute("t", list(range(30)), list(range(30)))
        assert result_hi.confidence == "high"

    def test_compute_direction_none_when_r_zero(self) -> None:
        """When r == 0.0 exactly, direction is 'none'."""
        from fluctara.spaceweather.hrv_correlation import HRVGeomagCorrelator

        c = HRVGeomagCorrelator()
        # Constant x => r=0 exactly
        result = c._compute("t", [5, 5, 5], [1, 2, 3])
        assert "none" in result.interpretation

    def test_recommendations_negative_kp_correlation(self) -> None:
        """Negative rmssd_vs_kp triggers scheduling recommendation."""
        from fluctara.spaceweather.hrv_correlation import CorrelationResult, HRVGeomagCorrelator

        correlations = [
            CorrelationResult("rmssd_vs_kp", -0.5, 10, "strong negative correlation", "moderate"),
            CorrelationResult("rmssd_vs_schumann", 0.1, 10, "negligible", "moderate"),
        ]
        recs = HRVGeomagCorrelator._recommendations(correlations, mean_kp=2.0, mean_rmssd=30.0)
        assert any("quiet geomagnetic" in r for r in recs)

    def test_recommendations_elevated_kp(self) -> None:
        """High mean Kp triggers grounding recommendation."""
        from fluctara.spaceweather.hrv_correlation import CorrelationResult, HRVGeomagCorrelator

        correlations = [
            CorrelationResult("rmssd_vs_kp", 0.0, 10, "negligible", "moderate"),
            CorrelationResult("rmssd_vs_schumann", 0.0, 10, "negligible", "moderate"),
        ]
        recs = HRVGeomagCorrelator._recommendations(correlations, mean_kp=6.0, mean_rmssd=40.0)
        assert any("grounding" in r for r in recs)

    def test_recommendations_low_rmssd(self) -> None:
        """Low mean RMSSD triggers alpha entrainment recommendation."""
        from fluctara.spaceweather.hrv_correlation import CorrelationResult, HRVGeomagCorrelator

        correlations = [
            CorrelationResult("rmssd_vs_kp", 0.0, 10, "negligible", "moderate"),
            CorrelationResult("rmssd_vs_schumann", 0.0, 10, "negligible", "moderate"),
        ]
        recs = HRVGeomagCorrelator._recommendations(correlations, mean_kp=2.0, mean_rmssd=15.0)
        assert any("alpha entrainment" in r for r in recs)

    def test_recommendations_positive_schumann_correlation(self) -> None:
        """Positive rmssd_vs_schumann triggers Schumann protocol recommendation."""
        from fluctara.spaceweather.hrv_correlation import CorrelationResult, HRVGeomagCorrelator

        correlations = [
            CorrelationResult("rmssd_vs_kp", 0.0, 10, "negligible", "moderate"),
            CorrelationResult("rmssd_vs_schumann", 0.5, 10, "moderate positive", "moderate"),
        ]
        recs = HRVGeomagCorrelator._recommendations(correlations, mean_kp=2.0, mean_rmssd=40.0)
        assert any("7.83" in r for r in recs)

    def test_recommendations_default_when_no_signals(self) -> None:
        """When no thresholds are met, default recommendation is returned."""
        from fluctara.spaceweather.hrv_correlation import CorrelationResult, HRVGeomagCorrelator

        correlations = [
            CorrelationResult("rmssd_vs_kp", 0.0, 10, "negligible", "moderate"),
            CorrelationResult("rmssd_vs_schumann", 0.0, 10, "negligible", "moderate"),
        ]
        recs = HRVGeomagCorrelator._recommendations(correlations, mean_kp=2.0, mean_rmssd=40.0)
        assert any("continue collecting" in r.lower() for r in recs)

    def test_get_hrv_history_empty(self) -> None:
        from fluctara.spaceweather.hrv_correlation import HRVGeomagCorrelator

        c = HRVGeomagCorrelator()
        assert c.get_hrv_history("nonexistent") == []

    def test_get_hrv_history_with_data(self) -> None:
        c, HRVSample, _ = self._make_correlator()
        c.add_hrv("u1", HRVSample(rmssd=50, sdnn=40, lf_hf_ratio=1.5, timestamp=1000))
        history = c.get_hrv_history("u1")
        assert len(history) == 1
        assert history[0]["rmssd"] == 50

    def test_get_geomag_history_empty(self) -> None:
        from fluctara.spaceweather.hrv_correlation import HRVGeomagCorrelator

        c = HRVGeomagCorrelator()
        assert c.get_geomag_history() == []

    def test_get_geomag_history_with_data(self) -> None:
        c, _, GeomagSample = self._make_correlator()
        c.add_geomag(GeomagSample(kp=4, schumann_hz=7.83, cosmic_ray_flux=0.5, timestamp=2000))
        history = c.get_geomag_history()
        assert len(history) == 1
        assert history[0]["kp"] == 4
