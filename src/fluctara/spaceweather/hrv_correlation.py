# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Hrv Correlation
"""Space weather ↔ HRV correlation analysis.

DISCLAIMER: The hypothesis that geomagnetic activity correlates with human HRV
is based on early-stage research (McCraty et al. 2017, Gmitrov & Ohkubo 2002).
Correlations computed here are exploratory — not clinical evidence.
"""

from __future__ import annotations

import math
import statistics
from dataclasses import dataclass
from typing import Any


@dataclass
class HRVSample:
    rmssd: float  # Root mean square of successive differences (ms)
    sdnn: float  # Standard deviation of NN intervals (ms)
    lf_hf_ratio: float  # Low-frequency / high-frequency power ratio
    timestamp: float  # Unix epoch


@dataclass
class GeomagSample:
    kp: float  # Planetary K-index (0–9)
    schumann_hz: float  # Schumann resonance fundamental (≈7.83 Hz)
    cosmic_ray_flux: float  # Normalized 0–1
    timestamp: float


@dataclass
class CorrelationResult:
    metric_pair: str
    pearson_r: float
    sample_count: int
    interpretation: str
    confidence: str


@dataclass
class HRVGeomagReport:
    """Summary of HRV–geomagnetic correlations for a user's data window."""

    user_id: str
    sample_count: int
    correlations: list[CorrelationResult]
    recommendations: list[str]
    mean_rmssd: float
    mean_kp: float


class HRVGeomagCorrelator:
    """Computes correlations between HRV metrics and geomagnetic indices."""

    def __init__(self) -> None:
        self._hrv: dict[str, list[HRVSample]] = {}
        self._geomag: list[GeomagSample] = []

    def add_hrv(self, user_id: str, sample: HRVSample) -> None:
        self._hrv.setdefault(user_id, []).append(sample)

    def add_geomag(self, sample: GeomagSample) -> None:
        self._geomag.append(sample)

    def analyze(self, user_id: str) -> HRVGeomagReport | None:
        hrv_samples = self._hrv.get(user_id)
        if not hrv_samples or len(hrv_samples) < 3 or len(self._geomag) < 3:
            return None

        # Align samples by nearest timestamp
        pairs = self._align(hrv_samples, self._geomag)
        if len(pairs) < 3:
            return None

        rmssd_vals = [h.rmssd for h, _ in pairs]
        sdnn_vals = [h.sdnn for h, _ in pairs]
        lf_hf_vals = [h.lf_hf_ratio for h, _ in pairs]
        kp_vals = [g.kp for _, g in pairs]
        schumann_vals = [g.schumann_hz for _, g in pairs]
        cosmic_vals = [g.cosmic_ray_flux for _, g in pairs]

        correlations = []

        # RMSSD vs Kp
        correlations.append(self._compute("rmssd_vs_kp", rmssd_vals, kp_vals))
        # SDNN vs Kp
        correlations.append(self._compute("sdnn_vs_kp", sdnn_vals, kp_vals))
        # LF/HF vs Kp (sympathovagal balance vs geomagnetic disturbance)
        correlations.append(self._compute("lf_hf_vs_kp", lf_hf_vals, kp_vals))
        # RMSSD vs Schumann resonance
        correlations.append(self._compute("rmssd_vs_schumann", rmssd_vals, schumann_vals))
        # SDNN vs cosmic ray flux
        correlations.append(self._compute("sdnn_vs_cosmic_rays", sdnn_vals, cosmic_vals))

        mean_rmssd = statistics.mean(rmssd_vals)
        mean_kp = statistics.mean(kp_vals)
        recs = self._recommendations(correlations, mean_kp, mean_rmssd)

        return HRVGeomagReport(
            user_id=user_id,
            sample_count=len(pairs),
            correlations=correlations,
            recommendations=recs,
            mean_rmssd=round(mean_rmssd, 2),
            mean_kp=round(mean_kp, 2),
        )

    def get_hrv_history(self, user_id: str) -> list[dict[str, Any]]:
        samples = self._hrv.get(user_id, [])
        return [
            {
                "rmssd": s.rmssd,
                "sdnn": s.sdnn,
                "lf_hf_ratio": s.lf_hf_ratio,
                "timestamp": s.timestamp,
            }
            for s in samples
        ]

    def get_geomag_history(self) -> list[dict[str, Any]]:
        return [
            {
                "kp": g.kp,
                "schumann_hz": g.schumann_hz,
                "cosmic_ray_flux": g.cosmic_ray_flux,
                "timestamp": g.timestamp,
            }
            for g in self._geomag
        ]

    @staticmethod
    def _align(
        hrv: list[HRVSample],
        geomag: list[GeomagSample],
    ) -> list[tuple[HRVSample, GeomagSample]]:
        """Match each HRV sample to the nearest geomagnetic sample by timestamp."""
        geo_sorted = sorted(geomag, key=lambda g: g.timestamp)
        pairs: list[tuple[HRVSample, GeomagSample]] = []
        for h in hrv:
            best = min(geo_sorted, key=lambda g: abs(g.timestamp - h.timestamp))
            if abs(best.timestamp - h.timestamp) < 3600:  # within 1 hour
                pairs.append((h, best))
        return pairs

    @staticmethod
    def _pearson(xs: list[float], ys: list[float]) -> float:
        n = len(xs)
        if n < 3:
            return 0.0
        mx = statistics.mean(xs)
        my = statistics.mean(ys)
        num = sum((x - mx) * (y - my) for x, y in zip(xs, ys, strict=True))
        dx = math.sqrt(sum((x - mx) ** 2 for x in xs))
        dy = math.sqrt(sum((y - my) ** 2 for y in ys))
        if dx < 1e-12 or dy < 1e-12:
            return 0.0
        return num / (dx * dy)

    def _compute(self, label: str, xs: list[float], ys: list[float]) -> CorrelationResult:
        r = self._pearson(xs, ys)
        abs_r = abs(r)
        if abs_r >= 0.7:
            interp = "strong"
        elif abs_r >= 0.4:
            interp = "moderate"
        elif abs_r >= 0.2:
            interp = "weak"
        else:
            interp = "negligible"

        direction = "positive" if r > 0 else "negative" if r < 0 else "none"
        confidence = "high" if len(xs) >= 30 else "moderate" if len(xs) >= 10 else "low"

        return CorrelationResult(
            metric_pair=label,
            pearson_r=round(r, 4),
            sample_count=len(xs),
            interpretation=f"{interp} {direction} correlation",
            confidence=confidence,
        )

    @staticmethod
    def _recommendations(
        correlations: list[CorrelationResult],
        mean_kp: float,
        mean_rmssd: float,
    ) -> list[str]:
        recs: list[str] = []
        kp_corr = next((c for c in correlations if c.metric_pair == "rmssd_vs_kp"), None)

        if kp_corr and kp_corr.pearson_r < -0.3:
            recs.append(
                "Your HRV decreases during geomagnetic disturbances — "
                "consider scheduling sessions during quiet geomagnetic periods (Kp < 3)"
            )

        if mean_kp >= 5:
            recs.append("Elevated geomagnetic activity detected — grounding protocols recommended")

        if mean_rmssd < 20:
            recs.append(
                "Low average RMSSD — parasympathetic activity may benefit from alpha entrainment"
            )

        schumann_corr = next(
            (c for c in correlations if c.metric_pair == "rmssd_vs_schumann"),
            None,
        )
        if schumann_corr and schumann_corr.pearson_r > 0.3:
            recs.append(
                "Positive RMSSD–Schumann correlation observed — "
                "Schumann-locked protocols (7.83 Hz) may amplify your response"
            )

        if not recs:
            recs.append(
                "Insufficient correlation signal — continue collecting data for stronger insights"
            )

        return recs
