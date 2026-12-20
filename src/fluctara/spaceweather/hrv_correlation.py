# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Hrv Correlation
"""Correlation of caller-supplied HRV metrics with the geomagnetic Kp index.

Associations between geomagnetic activity and heart-rate variability have been reported
(for example McCraty et al. 2017) but are not established, and a correlation in a handful
of a person's own readings is not evidence of any effect. This module computes Pearson's
r with its two-sided p-value for each HRV metric against Kp and draws no conclusion or
recommendation from them.

Earlier versions also correlated HRV with a Schumann frequency fixed at 7.83 Hz and a
"cosmic-ray flux" computed from Kp, reported strength labels without significance, and
turned the numbers into protocol advice.
"""

from __future__ import annotations

import math
import statistics
from dataclasses import dataclass
from typing import Any

from fluctara.stats import student_t_two_tailed_p


@dataclass(frozen=True)
class HRVSample:
    """One HRV measurement of a person; SDNN and LF/HF are optional."""

    rmssd: float
    sdnn: float | None
    lf_hf_ratio: float | None
    timestamp: float


@dataclass(frozen=True)
class GeomagSample:
    """One Kp value and the UTC epoch it applies to."""

    kp: float
    timestamp: float


@dataclass(frozen=True)
class CorrelationResult:
    """Pearson's r of one metric pair, with its two-sided p-value.

    ``pearson_r`` and ``p_value`` are ``None`` when either series is constant, because the
    coefficient is then undefined.
    """

    metric_pair: str
    pearson_r: float | None
    p_value: float | None
    sample_count: int


@dataclass(frozen=True)
class HRVGeomagReport:
    """Correlations of one person's HRV readings with Kp over the aligned samples.

    SDNN and LF/HF are correlated only when every aligned reading carries them.
    """

    user_id: str
    sample_count: int
    correlations: list[CorrelationResult]
    mean_rmssd: float
    mean_kp: float


def pearson_with_p(xs: list[float], ys: list[float]) -> tuple[float | None, float | None]:
    """Return Pearson's r and its two-sided p-value, or ``(None, None)`` if undefined.

    The p-value tests r against zero with Student's t on ``n - 2`` degrees of freedom.

    Parameters
    ----------
    xs : list[float]
        Observations for the first variable, paired by position.
    ys : list[float]
        Observations for the second variable, paired by position.

    Returns
    -------
    float | None
        Pearson correlation or ``None`` when undefined.
    float | None
        Two-sided p-value or ``None`` when undefined.

    Raises
    ------
    ValueError
        If the series differ in length or hold fewer than three values.
    """
    n = len(xs)
    if n != len(ys) or n < 3:
        raise ValueError("correlation needs two series of equal length, at least three values")
    mean_x = statistics.fmean(xs)
    mean_y = statistics.fmean(ys)
    sxx = sum((x - mean_x) ** 2 for x in xs)
    syy = sum((y - mean_y) ** 2 for y in ys)
    if sxx == 0.0 or syy == 0.0:
        return None, None
    sxy = sum((x - mean_x) * (y - mean_y) for x, y in zip(xs, ys, strict=True))
    r = max(-1.0, min(1.0, sxy / math.sqrt(sxx * syy)))
    if abs(r) == 1.0:
        return r, 0.0
    t = r * math.sqrt((n - 2) / (1.0 - r * r))
    return r, student_t_two_tailed_p(t, float(n - 2))


class HRVGeomagCorrelator:
    """Pairs each person's HRV readings with the nearest Kp value and correlates them."""

    ALIGNMENT_WINDOW_S = 3600.0

    def __init__(self) -> None:
        """Start with no readings."""
        self._hrv: dict[str, list[HRVSample]] = {}
        self._geomag: list[GeomagSample] = []

    def add_hrv(self, user_id: str, sample: HRVSample) -> None:
        """Record one HRV reading for ``user_id``."""
        self._hrv.setdefault(user_id, []).append(sample)

    def add_geomag(self, sample: GeomagSample) -> None:
        """Record one Kp value."""
        self._geomag.append(sample)

    def analyze(self, user_id: str) -> HRVGeomagReport | None:
        """Correlate RMSSD, and SDNN and LF/HF where supplied, with Kp.

        Returns ``None`` with fewer than three aligned pairs.
        """
        pairs = self._align(self._hrv.get(user_id, []), self._geomag)
        if len(pairs) < 3:
            return None
        kp_values = [geomag.kp for _, geomag in pairs]
        rmssd = [hrv.rmssd for hrv, _ in pairs]
        series: dict[str, list[float]] = {"rmssd_vs_kp": rmssd}
        sdnn = [hrv.sdnn for hrv, _ in pairs if hrv.sdnn is not None]
        if len(sdnn) == len(pairs):
            series["sdnn_vs_kp"] = sdnn
        lf_hf = [hrv.lf_hf_ratio for hrv, _ in pairs if hrv.lf_hf_ratio is not None]
        if len(lf_hf) == len(pairs):
            series["lf_hf_vs_kp"] = lf_hf
        correlations = []
        for label, values in series.items():
            r, p = pearson_with_p(values, kp_values)
            correlations.append(
                CorrelationResult(
                    metric_pair=label,
                    pearson_r=None if r is None else round(r, 4),
                    p_value=None if p is None else round(p, 6),
                    sample_count=len(pairs),
                )
            )
        return HRVGeomagReport(
            user_id=user_id,
            sample_count=len(pairs),
            correlations=correlations,
            mean_rmssd=round(statistics.fmean(rmssd), 2),
            mean_kp=round(statistics.fmean(kp_values), 2),
        )

    def get_hrv_history(self, user_id: str) -> list[dict[str, Any]]:
        """Return the recorded HRV readings of ``user_id``."""
        return [
            {
                "rmssd": sample.rmssd,
                "sdnn": sample.sdnn,
                "lf_hf_ratio": sample.lf_hf_ratio,
                "timestamp": sample.timestamp,
            }
            for sample in self._hrv.get(user_id, [])
        ]

    def get_geomag_history(self) -> list[dict[str, Any]]:
        """Return the recorded Kp values."""
        return [{"kp": sample.kp, "timestamp": sample.timestamp} for sample in self._geomag]

    @classmethod
    def _align(
        cls, hrv: list[HRVSample], geomag: list[GeomagSample]
    ) -> list[tuple[HRVSample, GeomagSample]]:
        """Match each HRV reading to the nearest Kp value within the alignment window."""
        if not geomag:
            return []
        pairs: list[tuple[HRVSample, GeomagSample]] = []
        for sample in hrv:
            nearest = min(geomag, key=lambda item: abs(item.timestamp - sample.timestamp))
            if abs(nearest.timestamp - sample.timestamp) < cls.ALIGNMENT_WINDOW_S:
                pairs.append((sample, nearest))
        return pairs
