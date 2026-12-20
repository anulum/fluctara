# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Temporal Analyzer
"""Temporal analyzer — signal analysis, cycle detection, trajectory prediction.

Consolidates Babylon temporal system (macro-scale forecasting, historical
event correlation) and temporal pattern intelligence (signal-level FFT,
cross-correlation, template matching).

Rust path: py_detect_cycles, py_detect_trend, py_cross_correlate, py_welch_psd.
"""

from __future__ import annotations

import time
from collections import deque
from dataclasses import dataclass, field
from datetime import datetime
from functools import lru_cache
from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    from fluctara_engine import py_cross_correlate as _rust_cross_correlate
    from fluctara_engine import py_detect_cycles as _rust_detect_cycles
    from fluctara_engine import py_detect_trend as _rust_detect_trend
    from fluctara_engine import py_welch_psd as _rust_welch_psd
else:
    try:
        from fluctara_engine import py_cross_correlate as _rust_cross_correlate
        from fluctara_engine import py_detect_cycles as _rust_detect_cycles
        from fluctara_engine import py_detect_trend as _rust_detect_trend
        from fluctara_engine import py_welch_psd as _rust_welch_psd
    except ImportError:
        _rust_cross_correlate = None
        _rust_detect_cycles = None
        _rust_detect_trend = None
        _rust_welch_psd = None

_HAS_RUST = _rust_cross_correlate is not None

HISTORICAL_EVENTS = [
    {
        "id": "EC_2008",
        "date": "2008-09-15",
        "title": "Global Financial Crisis",
        "severity": 0.95,
        "category": "economic",
    },
    {
        "id": "PAN_2020",
        "date": "2020-03-11",
        "title": "COVID-19 Pandemic",
        "severity": 0.95,
        "category": "pandemic",
    },
    {
        "id": "CON_2022",
        "date": "2022-02-24",
        "title": "Ukraine Conflict",
        "severity": 0.85,
        "category": "conflict",
    },
    {
        "id": "ND_2011",
        "date": "2011-03-11",
        "title": "Tōhoku Earthquake",
        "severity": 0.90,
        "category": "disaster",
    },
    {
        "id": "COS_2003",
        "date": "2003-10-28",
        "title": "Halloween Solar Storms",
        "severity": 0.70,
        "category": "cosmic",
    },
    {
        "id": "CLI_2023",
        "date": "2023-07-04",
        "title": "Record Global Heat",
        "severity": 0.75,
        "category": "climate",
    },
]


def _np() -> Any:
    import numpy as np

    return np


@lru_cache(maxsize=1)
def _normalized_templates() -> dict[str, Any]:
    np = _np()
    templates = {
        "circadian": np.sin(np.linspace(0, 2 * np.pi, 100)),
        "weekly": (
            np.sin(np.linspace(0, 2 * np.pi, 100)) * 0.7
            + np.sin(np.linspace(0, 4 * np.pi, 100)) * 0.3
        ),
        "stress_response": np.concatenate(
            [
                np.linspace(0, 1, 20),
                np.exp(-np.linspace(0, 3, 80)),
            ]
        ),
        "recovery": 1 - np.exp(-np.linspace(0, 4, 100)),
        "entrainment": (
            np.sin(np.linspace(0, 2 * np.pi, 100)) * (1 - np.exp(-np.linspace(0, 4, 100)))
        ),
    }
    return {
        name: (template - template.mean()) / (template.std() + 1e-10)
        for name, template in templates.items()
    }


@lru_cache(maxsize=1)
def _historical_event_dates() -> list[tuple[dict[str, Any], datetime]]:
    return [(evt, datetime.strptime(str(evt["date"]), "%Y-%m-%d")) for evt in HISTORICAL_EVENTS]


@dataclass
class SignalBuffer:
    """Bounded ring buffer of chronological signal samples and timestamps."""

    values: deque[float] = field(default_factory=lambda: deque(maxlen=10000))
    timestamps: deque[float] = field(default_factory=lambda: deque(maxlen=10000))


class TemporalAnalyzer:
    """Signal-level temporal intelligence: cycle detection, prediction, correlation."""

    def __init__(self) -> None:
        """Initialise an analyser with no buffered signal channels."""
        self._buffers: dict[str, SignalBuffer] = {}

    def ingest(self, signal_name: str, value: float, timestamp: float | None = None) -> None:
        """Append one sample (using ``time.monotonic()`` when ``timestamp`` is omitted)."""
        if signal_name not in self._buffers:
            self._buffers[signal_name] = SignalBuffer()
        buf = self._buffers[signal_name]
        buf.values.append(value)
        buf.timestamps.append(timestamp if timestamp is not None else time.monotonic())

    def detect_cycles(
        self, signal_name: str, min_freq: float = 0.001, max_freq: float = 1.0
    ) -> list[dict[str, Any]]:
        """FFT-based cycle detection with Hann windowing. Rust-accelerated when available."""
        buf = self._buffers.get(signal_name)
        if not buf or len(buf.values) < 64:
            return []

        # Rust path: returns Vec<(freq, period, amplitude, power)>
        if _HAS_RUST:
            values = list(buf.values)
            ts = list(buf.timestamps)
            sr = len(ts) / max(ts[-1] - ts[0], 1e-6)
            raw = _rust_detect_cycles(values, sr, min_freq, max_freq)
            cycles: list[dict[str, Any]] = []
            for item in raw if isinstance(raw, list) else []:
                freq, period, amplitude, power = item
                cycles.append(
                    {
                        "frequency_hz": round(freq, 6),
                        "period_s": round(period, 2),
                        "amplitude": round(amplitude, 4),
                        "phase": 0.0,
                        "power": round(power, 2),
                        "time_scale": _classify_timescale(period),
                    }
                )
            cycles.sort(key=lambda c: c["power"], reverse=True)
            return cycles[:10]

        # NumPy fallback
        np = _np()
        data = np.array(buf.values)
        ts = np.array(buf.timestamps)
        sr = len(ts) / max(ts[-1] - ts[0], 1e-6)

        centered = data - np.mean(data)
        spectrum = np.fft.rfft(centered * np.hanning(len(centered)))
        power = np.abs(spectrum) ** 2
        freqs = np.fft.rfftfreq(len(centered), d=1.0 / sr)

        mask = (freqs >= min_freq) & (freqs <= max_freq) & (freqs > 0)
        if not np.any(mask):
            return []

        masked_spectrum = spectrum[mask]
        p, f = power[mask], freqs[mask]
        threshold = np.mean(p) * 2
        cycles = []
        for i in range(1, len(p) - 1):
            if p[i] > p[i - 1] and p[i] > p[i + 1] and p[i] > threshold:
                period = 1.0 / f[i]
                cycles.append(
                    {
                        "frequency_hz": round(float(f[i]), 6),
                        "period_s": round(period, 2),
                        "amplitude": round(float(np.sqrt(2 * p[i] / len(centered))), 4),
                        "phase": round(float(np.angle(masked_spectrum[i])), 4),
                        "power": round(float(p[i]), 2),
                        "time_scale": _classify_timescale(period),
                    }
                )
        cycles.sort(key=lambda c: c["power"], reverse=True)
        return cycles[:10]

    def detect_trend(self, signal_name: str) -> dict[str, Any]:
        """Linear trend detection. Rust-accelerated when available."""
        buf = self._buffers.get(signal_name)
        if not buf or len(buf.values) < 10:
            return {"direction": "stable", "strength": 0.0}

        # Rust path: returns (slope, strength, direction_int)
        if _HAS_RUST:
            values = list(buf.values)
            slope, strength, direction_int = _rust_detect_trend(values)
            directions = {-1: "falling", 0: "stable", 1: "rising"}
            return {
                "direction": directions.get(direction_int, "stable"),
                "strength": round(strength, 4),
                "slope": round(slope, 6),
            }

        # NumPy fallback
        np = _np()
        data = np.array(buf.values)
        x = np.arange(len(data), dtype=float)
        x_mean, y_mean = x.mean(), data.mean()
        slope = float(np.sum((x - x_mean) * (data - y_mean)) / np.sum((x - x_mean) ** 2))
        std = float(np.std(data)) + 1e-10
        strength = min(1.0, abs(slope) / std * len(data))
        volatility = std / (abs(y_mean) + 1e-10)

        if volatility > 0.3 and strength < 0.3:
            direction = "volatile"
        elif abs(slope) < 1e-6:
            direction = "stable"
        else:
            direction = "rising" if slope > 0 else "falling"
        return {"direction": direction, "strength": round(strength, 4), "slope": round(slope, 6)}

    def predict(self, signal_name: str, horizon_s: float, n_points: int = 50) -> dict[str, Any]:
        """Ensemble prediction: degree-2 polynomial trend + top-3 cycle overlay."""
        np = _np()
        buf = self._buffers.get(signal_name)
        if not buf or len(buf.values) < 30:
            return {"values": [], "confidence": 0.0}
        data = np.array(buf.values)
        ts = np.array(buf.timestamps)
        sr = len(ts) / max(ts[-1] - ts[0], 1e-6)

        x = np.arange(len(data), dtype=float)
        coeffs = np.polyfit(x, data, 2)
        t_future = np.linspace(0, horizon_s, n_points)
        x_future = len(data) + t_future * sr
        trend = np.polyval(coeffs, x_future)

        cycles = self.detect_cycles(signal_name)
        cycle_sum = np.zeros(n_points)
        for c in cycles[:3]:
            cycle_sum += c["amplitude"] * np.sin(
                2 * np.pi * c["frequency_hz"] * t_future + c["phase"]
            )

        predicted = trend + cycle_sum
        confidence = max(0.2, min(0.9, len(data) / 500))
        return {
            "offsets_s": [round(float(t), 2) for t in t_future],
            "values": [round(float(v), 4) for v in predicted],
            "confidence": round(confidence, 3),
        }

    def correlate(self, signal_names: list[str], max_lag: int = 100) -> list[dict[str, Any]]:
        """Pairwise cross-correlation. Rust-accelerated when available."""
        results = []
        for i, s1 in enumerate(signal_names):
            for s2 in signal_names[i + 1 :]:
                b1, b2 = self._buffers.get(s1), self._buffers.get(s2)
                if not b1 or not b2:
                    continue
                n = min(len(b1.values), len(b2.values))
                if n < 50:
                    continue

                v1 = list(b1.values)[-n:]
                v2 = list(b2.values)[-n:]

                # Rust path: returns (coefficient, lag)
                if _HAS_RUST:
                    coeff, lag = _rust_cross_correlate(v1, v2, max_lag)
                    if abs(coeff) > 0.3:
                        results.append(
                            {
                                "source": s1,
                                "target": s2,
                                "coefficient": round(coeff, 4),
                                "lag_samples": lag,
                                "type": "direct" if lag == 0 else "lagged",
                            }
                        )
                    continue

                # NumPy fallback
                np = _np()
                a1 = np.array(v1)
                a2 = np.array(v2)
                a1 = (a1 - a1.mean()) / (a1.std() + 1e-10)
                a2 = (a2 - a2.mean()) / (a2.std() + 1e-10)
                corr = np.correlate(a1, a2, mode="full") / n
                mid = len(corr) // 2
                lo, hi = max(0, mid - max_lag), mid + max_lag + 1
                window = corr[lo:hi]
                best_idx = int(np.argmax(np.abs(window)))
                best_lag = best_idx - min(mid, max_lag)
                best_corr = float(window[best_idx])
                if abs(best_corr) > 0.3:
                    results.append(
                        {
                            "source": s1,
                            "target": s2,
                            "coefficient": round(best_corr, 4),
                            "lag_samples": best_lag,
                            "type": "direct" if best_lag == 0 else "lagged",
                        }
                    )
        return results

    def match_templates(self, signal_name: str, threshold: float = 0.7) -> list[dict[str, Any]]:
        """Sliding-window template matching against canonical waveforms."""
        np = _np()
        buf = self._buffers.get(signal_name)
        if not buf or len(buf.values) < 100:
            return []
        data = np.array(buf.values)
        data_norm = (data - data.mean()) / (data.std() + 1e-10)
        matches = []
        for name, template in _normalized_templates().items():
            n = len(template)
            if len(data_norm) < n:
                continue
            best_corr, best_pos = 0.0, 0
            for start in range(0, len(data_norm) - n + 1, max(1, n // 4)):
                r = float(np.corrcoef(data_norm[start : start + n], template)[0, 1])
                if abs(r) > abs(best_corr):
                    best_corr, best_pos = r, start
            if abs(best_corr) >= threshold:
                matches.append(
                    {"template": name, "correlation": round(best_corr, 4), "position": best_pos}
                )
        return matches

    def get_events_near(self, date: datetime, window_days: int = 30) -> list[dict[str, Any]]:
        """Historical events within window or on anniversary."""
        target = date.replace(tzinfo=None) if date.tzinfo else date
        results = []
        for evt, evt_date in _historical_event_dates():
            delta = abs((target - evt_date).days)
            if delta <= window_days:
                results.append({**evt, "distance_days": delta})
                continue
            try:
                anniversary = evt_date.replace(year=target.year)
                ann_delta = abs((target - anniversary).days)
                if ann_delta <= 7:
                    results.append({**evt, "distance_days": ann_delta, "anniversary": True})
            except ValueError:
                pass
        return results

    def welch_psd(
        self,
        signal_name: str,
        segment_len: int = 256,
        overlap: float = 0.5,
    ) -> list[tuple[float, float]] | None:
        """Welch's periodogram (frequencies, power density). Rust path: py_welch_psd."""
        buf = self._buffers.get(signal_name)
        if not buf or len(buf.values) < segment_len:
            return None
        if not _HAS_RUST:
            return None
        values = list(buf.values)
        ts = list(buf.timestamps)
        sr = len(ts) / max(ts[-1] - ts[0], 1e-6)
        # py_welch_psd(signal, sample_rate, segment_len, overlap) — 50% overlap.
        freqs, powers = _rust_welch_psd(values, sr, segment_len, overlap)
        return list(zip(freqs, powers, strict=True))

    def buffer_size(self, signal_name: str) -> int:
        """Return the number of buffered samples for ``signal_name`` (``0`` if unknown)."""
        buf = self._buffers.get(signal_name)
        return len(buf.values) if buf else 0

    def channels(self) -> list[str]:
        """Names of every buffered signal, in first-ingest order."""
        return list(self._buffers)

    def tail(self, signal_name: str, n: int) -> tuple[list[float], list[float]]:
        """Return the newest ``n`` samples of one signal as (values, timestamps).

        An unknown signal yields two empty lists; a buffer shorter than ``n``
        is returned whole. Used by the write-behind persistence to snapshot
        the chunk since the last flush boundary.
        """
        buf = self._buffers.get(signal_name)
        if not buf:
            return [], []
        return list(buf.values)[-n:], list(buf.timestamps)[-n:]


def _classify_timescale(period_s: float) -> str:
    if period_s < 60:
        return "micro"
    if period_s < 3600:
        return "short"
    if period_s < 86400:
        return "medium"
    if period_s < 604800:
        return "long"
    if period_s < 2_592_000:
        return "extended"
    if period_s < 31_536_000:
        return "macro"
    return "cosmic"
