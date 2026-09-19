# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — HRV–Kp correlation tests
"""HRV–Kp correlation: Pearson's r with its p-value, alignment, and no invented inputs."""

from __future__ import annotations

import pytest
from scipy import stats

from fluctara.spaceweather.hrv_correlation import (
    GeomagSample,
    HRVGeomagCorrelator,
    HRVSample,
    pearson_with_p,
)

_T0 = 1_700_000_000.0


def _correlator(n: int = 10, sdnn: bool = True, lf_hf: bool = True) -> HRVGeomagCorrelator:
    """Return a correlator with ``n`` aligned readings whose RMSSD falls as Kp rises."""
    correlator = HRVGeomagCorrelator()
    for i in range(n):
        timestamp = _T0 + i * 600
        correlator.add_hrv(
            "user1",
            HRVSample(
                rmssd=40.0 - i * 1.5 + (0.7 if i % 3 == 0 else 0.0),
                sdnn=50.0 - i + (0.4 if i % 2 else 0.0) if sdnn else None,
                lf_hf_ratio=1.0 + i * 0.1 if lf_hf else None,
                timestamp=timestamp,
            ),
        )
        correlator.add_geomag(GeomagSample(kp=2.0 + i * 0.3, timestamp=timestamp))
    return correlator


def test_pearson_with_p_matches_scipy() -> None:
    """r and the two-sided p-value agree with SciPy's pearsonr."""
    xs = [1.0, 2.0, 4.0, 3.5, 6.0, 5.5]
    ys = [2.1, 2.9, 5.2, 3.3, 6.8, 4.9]
    r, p = pearson_with_p(xs, ys)
    expected = stats.pearsonr(xs, ys)
    assert r == pytest.approx(expected.statistic, rel=1e-12)
    assert p == pytest.approx(expected.pvalue, rel=1e-6)


def test_pearson_with_p_perfect_and_constant_series() -> None:
    """A perfect line has p 0; a constant series is undefined, not zero."""
    assert pearson_with_p([1.0, 2.0, 3.0], [2.0, 4.0, 6.0]) == (1.0, 0.0)
    assert pearson_with_p([1.0, 2.0, 3.0], [6.0, 4.0, 2.0]) == (-1.0, 0.0)
    assert pearson_with_p([1.0, 1.0, 1.0], [1.0, 2.0, 3.0]) == (None, None)
    assert pearson_with_p([1.0, 2.0, 3.0], [5.0, 5.0, 5.0]) == (None, None)


@pytest.mark.parametrize(("xs", "ys"), [([1.0, 2.0], [1.0, 2.0]), ([1.0, 2.0, 3.0], [1.0, 2.0])])
def test_pearson_with_p_rejects_short_or_unequal_series(xs: list[float], ys: list[float]) -> None:
    """Fewer than three values or unequal lengths raise."""
    with pytest.raises(ValueError, match="at least three"):
        pearson_with_p(xs, ys)


def test_report_correlates_every_supplied_metric_with_kp() -> None:
    """RMSSD, SDNN and LF/HF each get r, p and the pair count; means are reported."""
    report = _correlator().analyze("user1")
    assert report is not None
    assert report.user_id == "user1"
    assert report.sample_count == 10
    assert [c.metric_pair for c in report.correlations] == [
        "rmssd_vs_kp",
        "sdnn_vs_kp",
        "lf_hf_vs_kp",
    ]
    rmssd = report.correlations[0]
    assert rmssd.pearson_r is not None and rmssd.pearson_r < -0.9
    assert rmssd.p_value is not None and rmssd.p_value < 0.001
    assert all(c.sample_count == 10 for c in report.correlations)
    assert report.mean_kp == pytest.approx(3.35)
    assert not hasattr(report, "recommendations")


def test_report_omits_metrics_not_supplied_for_every_reading() -> None:
    """SDNN and LF/HF are left out rather than filled with invented values."""
    report = _correlator(sdnn=False, lf_hf=False).analyze("user1")
    assert report is not None
    assert [c.metric_pair for c in report.correlations] == ["rmssd_vs_kp"]
    correlator = _correlator(n=3)
    correlator.add_hrv("user1", HRVSample(30.0, None, 1.2, _T0 + 1800))
    partial = correlator.analyze("user1")
    assert partial is not None
    assert [c.metric_pair for c in partial.correlations] == ["rmssd_vs_kp", "lf_hf_vs_kp"]


def test_constant_kp_gives_undefined_correlations() -> None:
    """With Kp constant, every correlation is reported as undefined."""
    correlator = HRVGeomagCorrelator()
    for i in range(4):
        correlator.add_hrv("u", HRVSample(40.0 - i, 50.0 - i, 1.0 + i, _T0 + i * 600))
        correlator.add_geomag(GeomagSample(3.0, _T0 + i * 600))
    report = correlator.analyze("u")
    assert report is not None
    assert all(c.pearson_r is None and c.p_value is None for c in report.correlations)


def test_analysis_needs_three_aligned_pairs() -> None:
    """Unknown users, missing Kp, too few readings and distant timestamps give no report."""
    assert HRVGeomagCorrelator().analyze("nobody") is None
    no_kp = HRVGeomagCorrelator()
    for i in range(5):
        no_kp.add_hrv("u", HRVSample(40.0, 50.0, 1.0, _T0 + i))
    assert no_kp.analyze("u") is None
    assert _correlator(n=2).analyze("user1") is None
    distant = HRVGeomagCorrelator()
    for i in range(5):
        distant.add_hrv("u", HRVSample(40.0 + i, 50.0, 1.0, _T0 + i * 600))
    distant.add_geomag(GeomagSample(2.0, _T0 + 10 * 3600))
    assert distant.analyze("u") is None


def test_alignment_pairs_each_reading_with_the_nearest_kp_within_an_hour() -> None:
    """A reading takes the nearest Kp; one more than an hour from any Kp is dropped."""
    correlator = HRVGeomagCorrelator()
    for i, rmssd in enumerate((40.0, 38.0, 35.0)):
        correlator.add_hrv("u", HRVSample(rmssd, None, None, _T0 + i * 1200 + 60))
        correlator.add_geomag(GeomagSample(2.0 + i, _T0 + i * 1200))
    correlator.add_hrv("u", HRVSample(10.0, None, None, _T0 + 5 * 3600))
    report = correlator.analyze("u")
    assert report is not None
    assert report.sample_count == 3
    assert report.mean_kp == 3.0


def test_history_accessors_return_what_was_recorded() -> None:
    """HRV history is per user and Kp history is global."""
    correlator = HRVGeomagCorrelator()
    assert correlator.get_hrv_history("u") == []
    assert correlator.get_geomag_history() == []
    correlator.add_hrv("u", HRVSample(40.0, None, 1.1, _T0))
    correlator.add_geomag(GeomagSample(2.5, _T0))
    assert correlator.get_hrv_history("u") == [
        {"rmssd": 40.0, "sdnn": None, "lf_hf_ratio": 1.1, "timestamp": _T0}
    ]
    assert correlator.get_geomag_history() == [{"kp": 2.5, "timestamp": _T0}]
