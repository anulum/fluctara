# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Test Hrv Correlation

from __future__ import annotations

from fluctara.spaceweather.hrv_correlation import (
    GeomagSample,
    HRVGeomagCorrelator,
    HRVSample,
)


def _make_correlator(n: int = 10):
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


def test_analyze_produces_report():
    c = _make_correlator(10)
    report = c.analyze("user1")
    assert report is not None
    assert report.user_id == "user1"
    assert report.sample_count == 10
    assert len(report.correlations) == 5
    assert report.mean_rmssd > 0
    assert report.mean_kp > 0


def test_analyze_insufficient_data():
    c = HRVGeomagCorrelator()
    c.add_hrv("u2", HRVSample(10.0, 20.0, 1.0, 1000.0))
    assert c.analyze("u2") is None


def test_analyze_unknown_user():
    c = _make_correlator(5)
    assert c.analyze("nobody") is None


def test_correlation_interpretation():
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


def test_negative_rmssd_kp_correlation():
    """Increasing Kp with decreasing RMSSD should produce negative r."""
    c = _make_correlator(10)
    report = c.analyze("user1")
    kp_corr = next(cr for cr in report.correlations if cr.metric_pair == "rmssd_vs_kp")
    assert kp_corr.pearson_r < 0


def test_recommendations_present():
    c = _make_correlator(10)
    report = c.analyze("user1")
    assert len(report.recommendations) >= 1


def test_hrv_history():
    c = _make_correlator(5)
    history = c.get_hrv_history("user1")
    assert len(history) == 5
    assert "rmssd" in history[0]


def test_geomag_history():
    c = _make_correlator(5)
    history = c.get_geomag_history()
    assert len(history) == 5
    assert "kp" in history[0]


def test_alignment_rejects_distant_timestamps():
    """Samples more than 1 hour apart should not be aligned."""
    c = HRVGeomagCorrelator()
    for i in range(5):
        c.add_hrv("u3", HRVSample(30.0, 40.0, 1.0, 1000.0 + i * 100))
        c.add_geomag(GeomagSample(3.0, 7.83, 0.5, 1000.0 + i * 100 + 7200))
    assert c.analyze("u3") is None
