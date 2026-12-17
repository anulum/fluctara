# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Discovery
"""Discovery insight miner — automated cross-domain correlation analysis.

Finds novel patterns across temporal, physiological, contextual, and
behavioural data that no entrainment platform has ever cross-correlated.

Rust path: _pearson → py_pearson_r (19µs/1K), _linear_slope → py_linear_slope (12µs/1K).

Five discovery dimensions (each an analysis method run by ``discover_all``):
1. Session spacing × cumulative benefit (learning science) — ``_spacing_effect``
2. Time-of-day × entrainment response (circadian personalisation) —
   ``_time_of_day_response``
3. Pre-session HRV baseline × EVS response (stress stratification) —
   ``_hrv_stratification``
4. Within-streak habituation, i.e. diminishing returns across consecutive
   sessions (gamification analysis) — ``_habituation_analysis``
5. Beat-frequency band × EVS response, the user's frequency sweet-spot —
   ``_frequency_response``

Each discovery yields a DiscoveryInsight with effect size, confidence,
and actionable recommendation.
"""

from __future__ import annotations

import math
from dataclasses import dataclass, field
from datetime import datetime
from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    from fluctara_engine import py_linear_slope as _rust_slope
    from fluctara_engine import py_pearson_r as _rust_pearson
else:
    try:
        from fluctara_engine import py_linear_slope as _rust_slope
        from fluctara_engine import py_pearson_r as _rust_pearson
    except ImportError:
        _rust_slope = None
        _rust_pearson = None

_HAS_RUST = _rust_slope is not None


@dataclass
class DiscoveryInsight:
    """One discovered pattern: effect size, confidence, sample size and a recommendation."""

    dimension: str
    title: str
    description: str
    effect_size: float  # Cohen's d or Pearson r
    confidence: float  # 0–1
    sample_size: int
    actionable: bool
    recommendation: str
    data: dict[str, Any] = field(default_factory=dict)


@dataclass
class SessionRecord:
    """Lightweight session snapshot for correlation analysis."""

    session_id: str
    user_id: str
    timestamp: datetime
    protocol_id: str
    duration_s: float
    evs_avg: float
    evs_grade: str
    beat_hz: float = 0.0
    pre_hrv_rmssd: float = 0.0
    hour_of_day: int = 12
    day_of_week: int = 0


def _pearson(x: list[float], y: list[float]) -> float:
    n = min(len(x), len(y))
    if n < 3:
        return 0.0
    if _HAS_RUST:
        return float(_rust_pearson(x[:n], y[:n]))
    mx = sum(x[:n]) / n
    my = sum(y[:n]) / n
    cov = sum((x[i] - mx) * (y[i] - my) for i in range(n))
    vx = sum((x[i] - mx) ** 2 for i in range(n))
    vy = sum((y[i] - my) ** 2 for i in range(n))
    denom = math.sqrt(vx * vy)
    return cov / denom if denom > 1e-10 else 0.0


def _linear_slope(values: list[float]) -> float:
    n = len(values)
    if n < 2:
        return 0.0
    if _HAS_RUST:
        return float(_rust_slope(values))
    sx = sum(range(n))
    sy = sum(values)
    sxy = sum(i * v for i, v in enumerate(values))
    sxx = sum(i * i for i in range(n))
    denom = n * sxx - sx * sx
    return (n * sxy - sx * sy) / denom if abs(denom) > 1e-10 else 0.0


class InsightMiner:
    """Cross-domain correlation discovery for entrainment sessions."""

    def __init__(self) -> None:
        """Start with no sessions."""
        self._sessions: list[SessionRecord] = []

    def add_session(self, record: SessionRecord) -> None:
        """Add one session record."""
        self._sessions.append(record)

    def add_sessions(self, records: list[SessionRecord]) -> None:
        """Add several session records."""
        self._sessions.extend(records)

    @property
    def session_count(self) -> int:
        """Number of session records held."""
        return len(self._sessions)

    def discover_all(self, user_id: str | None = None) -> list[DiscoveryInsight]:
        """Run all discovery analyses. Filter by user_id if provided."""
        sessions = self._sessions
        if user_id:
            sessions = [s for s in sessions if s.user_id == user_id]

        if len(sessions) < 10:
            return [
                DiscoveryInsight(
                    dimension="insufficient_data",
                    title="Not enough sessions",
                    description=f"Need at least 10 sessions, have {len(sessions)}",
                    effect_size=0.0,
                    confidence=0.0,
                    sample_size=len(sessions),
                    actionable=False,
                    recommendation="Complete more sessions to enable discovery",
                )
            ]

        insights = []
        insights.extend(self._spacing_effect(sessions))
        insights.extend(self._time_of_day_response(sessions))
        insights.extend(self._hrv_stratification(sessions))
        insights.extend(self._habituation_analysis(sessions))
        insights.extend(self._frequency_response(sessions))

        insights.sort(key=lambda x: abs(x.effect_size), reverse=True)
        return insights

    def _spacing_effect(self, sessions: list[SessionRecord]) -> list[DiscoveryInsight]:
        """Session spacing × cumulative benefit (Cepeda et al. 2006)."""
        sorted_s = sorted(sessions, key=lambda s: s.timestamp)
        intervals: list[float] = []
        evs_deltas: list[float] = []

        for i in range(1, len(sorted_s)):
            gap_h = (sorted_s[i].timestamp - sorted_s[i - 1].timestamp).total_seconds() / 3600
            if 0.5 < gap_h < 168:  # 30min to 1 week
                intervals.append(gap_h)
                evs_deltas.append(sorted_s[i].evs_avg - sorted_s[i - 1].evs_avg)

        if len(intervals) < 5:
            return []

        r = _pearson(intervals, evs_deltas)
        insights = []

        if abs(r) > 0.15:
            direction = "longer" if r > 0 else "shorter"
            insights.append(
                DiscoveryInsight(
                    dimension="spacing_effect",
                    title="Session spacing affects improvement",
                    description=(
                        f"Pearson r={r:.3f} between inter-session interval and "
                        f"EVS improvement. {direction.title()} gaps between sessions "
                        f"correlate with better outcomes."
                    ),
                    effect_size=r,
                    confidence=min(1.0, len(intervals) / 30),
                    sample_size=len(intervals),
                    actionable=True,
                    recommendation=(
                        f"Try {direction} intervals between sessions. "
                        f"Current median: {sorted(intervals)[len(intervals) // 2]:.0f}h"
                    ),
                    data={"median_interval_h": sorted(intervals)[len(intervals) // 2]},
                )
            )

        return insights

    def _time_of_day_response(self, sessions: list[SessionRecord]) -> list[DiscoveryInsight]:
        """User-specific circadian entrainment acrophase."""
        hourly: dict[int, list[float]] = {}
        for s in sessions:
            h = s.hour_of_day
            hourly.setdefault(h, []).append(s.evs_avg)

        if len(hourly) < 4:
            return []

        hour_means: dict[int, float] = {
            h: sum(v) / len(v) for h, v in hourly.items() if len(v) >= 2
        }

        if len(hour_means) < 4:
            return []

        best_hour = max(hour_means, key=lambda h: hour_means[h])
        worst_hour = min(hour_means, key=lambda h: hour_means[h])
        spread = hour_means[best_hour] - hour_means[worst_hour]

        if spread > 5:
            return [
                DiscoveryInsight(
                    dimension="circadian_response",
                    title="Time-of-day affects your entrainment",
                    description=(
                        f"Best hour: {best_hour}:00 (avg EVS {hour_means[best_hour]:.1f}), "
                        f"worst: {worst_hour}:00 (avg EVS {hour_means[worst_hour]:.1f}). "
                        f"Spread: {spread:.1f} points."
                    ),
                    effect_size=spread / 50.0,
                    confidence=min(1.0, sum(len(v) for v in hourly.values()) / 50),
                    sample_size=sum(len(v) for v in hourly.values()),
                    actionable=True,
                    recommendation=f"Schedule sessions around {best_hour}:00 for optimal results",
                    data={"best_hour": best_hour, "worst_hour": worst_hour, "spread": spread},
                )
            ]

        return []

    def _hrv_stratification(self, sessions: list[SessionRecord]) -> list[DiscoveryInsight]:
        """Pre-session HRV baseline × EVS response surface."""
        with_hrv = [(s.pre_hrv_rmssd, s.evs_avg) for s in sessions if s.pre_hrv_rmssd > 0]
        if len(with_hrv) < 10:
            return []

        rmssd = [h for h, _ in with_hrv]
        evs = [e for _, e in with_hrv]
        r = _pearson(rmssd, evs)

        if abs(r) > 0.2:
            direction = "higher" if r > 0 else "lower"
            return [
                DiscoveryInsight(
                    dimension="hrv_stratification",
                    title="Your HRV baseline predicts session quality",
                    description=(
                        f"Pearson r={r:.3f}: {direction} pre-session HRV correlates "
                        f"with better entrainment. This suggests your autonomic state "
                        f"gates entrainment effectiveness."
                    ),
                    effect_size=r,
                    confidence=min(1.0, len(with_hrv) / 30),
                    sample_size=len(with_hrv),
                    actionable=True,
                    recommendation=(
                        "Do 2–3 minutes of slow breathing before sessions to raise HRV baseline"
                        if r > 0
                        else "Sessions during mild sympathetic activation may be optimal"
                    ),
                )
            ]

        return []

    def _habituation_analysis(self, sessions: list[SessionRecord]) -> list[DiscoveryInsight]:
        """Detect within-streak habituation (declining EVS in consecutive sessions)."""
        sorted_s = sorted(sessions, key=lambda s: s.timestamp)
        streaks: list[list[float]] = []
        current: list[float] = [sorted_s[0].evs_avg]

        for i in range(1, len(sorted_s)):
            gap = (sorted_s[i].timestamp - sorted_s[i - 1].timestamp).total_seconds() / 3600
            if gap < 36:  # consecutive = within 36 hours
                current.append(sorted_s[i].evs_avg)
            else:
                if len(current) >= 3:
                    streaks.append(current)
                current = [sorted_s[i].evs_avg]

        if len(current) >= 3:
            streaks.append(current)

        if not streaks:
            return []

        slopes = [_linear_slope(streak) for streak in streaks]
        avg_slope = sum(slopes) / len(slopes)

        if avg_slope < -0.5:
            return [
                DiscoveryInsight(
                    dimension="habituation",
                    title="Consecutive sessions show diminishing returns",
                    description=(
                        f"Average EVS trend within streaks: {avg_slope:.2f}/session. "
                        f"Analysed {len(streaks)} streaks of 3+ consecutive sessions."
                    ),
                    effect_size=avg_slope / 5.0,
                    confidence=min(1.0, len(streaks) / 10),
                    sample_size=sum(len(s) for s in streaks),
                    actionable=True,
                    recommendation="Take rest days between sessions to prevent habituation",
                    data={"streak_count": len(streaks), "avg_slope": avg_slope},
                )
            ]

        return []

    def _frequency_response(self, sessions: list[SessionRecord]) -> list[DiscoveryInsight]:
        """Beat frequency × EVS response — find user's sweet spot."""
        freq_evs = [(s.beat_hz, s.evs_avg) for s in sessions if s.beat_hz > 0]
        if len(freq_evs) < 10:
            return []

        # Standard EEG band boundaries (Hz)
        _DELTA_MAX = 4.0
        _THETA_MAX = 8.0
        _ALPHA_MAX = 13.0
        _BETA_MAX = 30.0

        bands: dict[str, list[float]] = {
            "delta": [],
            "theta": [],
            "alpha": [],
            "beta": [],
            "gamma": [],
        }
        for hz, evs in freq_evs:
            if hz < _DELTA_MAX:
                bands["delta"].append(evs)
            elif hz < _THETA_MAX:
                bands["theta"].append(evs)
            elif hz < _ALPHA_MAX:
                bands["alpha"].append(evs)
            elif hz < _BETA_MAX:
                bands["beta"].append(evs)
            else:
                bands["gamma"].append(evs)

        band_means = {b: sum(v) / len(v) for b, v in bands.items() if len(v) >= 3}

        if len(band_means) < 2:
            return []

        best_band = max(band_means, key=lambda b: band_means[b])
        worst_band = min(band_means, key=lambda b: band_means[b])
        spread = band_means[best_band] - band_means[worst_band]

        if spread > 5:
            return [
                DiscoveryInsight(
                    dimension="frequency_response",
                    title=f"You respond best to {best_band} frequencies",
                    description=(
                        f"Best band: {best_band} (avg EVS {band_means[best_band]:.1f}), "
                        f"worst: {worst_band} (avg EVS {band_means[worst_band]:.1f}). "
                        f"Spread: {spread:.1f} points."
                    ),
                    effect_size=spread / 50.0,
                    confidence=min(1.0, sum(len(v) for v in bands.values()) / 40),
                    sample_size=len(freq_evs),
                    actionable=True,
                    recommendation=f"Prioritise {best_band}-band protocols for best results",
                    data={"band_means": band_means, "best_band": best_band},
                )
            ]

        return []
