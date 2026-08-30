# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Cymatics Generator
"""Cymatics pattern generator: Chladni/Faraday patterns, oscilloscope, spectrum, Lissajous."""

from __future__ import annotations

from enum import StrEnum
from typing import Any

import numpy as np

from fluctara.cymatics.fields import FIELD_BUILDERS, FieldError, FieldPair

try:
    from fluctara_engine import (
        py_chladni_pattern as _rust_chladni,
    )
    from fluctara_engine import (
        py_faraday_pattern as _rust_faraday,
    )
    from fluctara_engine import (
        py_lissajous_pattern as _rust_lissajous,
    )

    _HAS_RUST = True
except ImportError:
    _HAS_RUST = False


class PatternType(StrEnum):
    """Every figure this side can produce.

    The six circular figures below were browser-only until
    :mod:`fluctara.cymatics.fields` gave them renderers. They are field pairs
    rather than still fields, because a figure that cannot move cannot be a
    video and the way these move must never be a change in brightness.
    """

    CHLADNI = "chladni"
    FARADAY = "faraday"
    LISSAJOUS = "lissajous"
    OSCILLOSCOPE = "oscilloscope"
    SPECTRUM = "spectrum"
    MEMBRANE = "membrane"
    CONCENTRIC = "concentric"
    SPIRAL_RIGHT = "spiral-right"
    SPIRAL_LEFT = "spiral-left"
    DOUBLE_SPIRAL = "double-spiral"
    TUNNEL = "tunnel"


class CymaticsGenerator:
    def __init__(self, resolution: int = 128):
        self._res = resolution

    def chladni(self, m: int = 3, n: int = 5, frequency: float = 440.0) -> dict[str, Any]:
        """Chladni plate pattern: cos(m*pi*x)*cos(n*pi*y) - cos(n*pi*x)*cos(m*pi*y) = 0"""
        if _HAS_RUST:
            flat = _rust_chladni(self._res, n, m, frequency)
            data = [flat[i * self._res : (i + 1) * self._res] for i in range(self._res)]
            nodal = sum(1 for v in flat if abs(v) < 0.05) / len(flat)
            return {
                "type": "chladni",
                "m": m,
                "n": n,
                "frequency": frequency,
                "resolution": self._res,
                "data": data,
                "nodal_fraction": nodal,
            }
        x = np.linspace(0, 1, self._res)
        y = np.linspace(0, 1, self._res)
        X, Y = np.meshgrid(x, y)
        Z = np.cos(m * np.pi * X) * np.cos(n * np.pi * Y) - np.cos(n * np.pi * X) * np.cos(
            m * np.pi * Y
        )
        Z = Z / (np.max(np.abs(Z)) + 1e-12)
        return {
            "type": "chladni",
            "m": m,
            "n": n,
            "frequency": frequency,
            "resolution": self._res,
            "data": Z.tolist(),
            "nodal_fraction": float(np.mean(np.abs(Z) < 0.05)),
        }

    def faraday(
        self, frequency: float = 80.0, amplitude: float = 0.8, viscosity: float = 0.1
    ) -> dict[str, Any]:
        """Faraday wave pattern on circular domain."""
        if _HAS_RUST:
            flat = _rust_faraday(self._res, frequency, viscosity)
            data = [flat[i * self._res : (i + 1) * self._res] for i in range(self._res)]
            return {
                "type": "faraday",
                "frequency": frequency,
                "amplitude": amplitude,
                "resolution": self._res,
                "data": data,
            }
        r = np.linspace(0, 1, self._res)
        theta = np.linspace(0, 2 * np.pi, self._res)
        R, T = np.meshgrid(r, theta)
        k = 2 * np.pi * frequency / 343.0
        from scipy.special import j0

        Z = amplitude * j0(k * R * 10) * np.cos(3 * T)
        Z = Z / (np.max(np.abs(Z)) + 1e-12)
        return {
            "type": "faraday",
            "frequency": frequency,
            "amplitude": amplitude,
            "resolution": self._res,
            "data": Z.tolist(),
        }

    def lissajous(
        self, freq_x: float = 3.0, freq_y: float = 4.0, phase: float = 0.0, n_points: int = 1000
    ) -> dict[str, Any]:
        if _HAS_RUST:
            pts = _rust_lissajous(freq_x, freq_y, phase, n_points)
            return {
                "type": "lissajous",
                "freq_x": freq_x,
                "freq_y": freq_y,
                "phase": phase,
                "x": [p[0] for p in pts],
                "y": [p[1] for p in pts],
            }
        t = np.linspace(0, 2 * np.pi, n_points)
        x = np.sin(freq_x * t + phase)
        y = np.sin(freq_y * t)
        return {
            "type": "lissajous",
            "freq_x": freq_x,
            "freq_y": freq_y,
            "phase": phase,
            "x": x.tolist(),
            "y": y.tolist(),
        }

    def oscilloscope(
        self,
        frequencies: list[float],
        amplitudes: list[float] | None = None,
        duration_ms: float = 50.0,
        sample_rate: int = 44100,
    ) -> dict[str, Any]:
        n = int(sample_rate * duration_ms / 1000)
        t = np.linspace(0, duration_ms / 1000, n)
        amps = amplitudes or [1.0 / len(frequencies)] * len(frequencies)
        signal = np.zeros(n)
        for f, a in zip(frequencies, amps, strict=False):
            signal += a * np.sin(2 * np.pi * f * t)
        return {
            "type": "oscilloscope",
            "frequencies": frequencies,
            "samples": n,
            "data": signal.tolist(),
            "peak": float(np.max(np.abs(signal))),
            "rms": float(np.sqrt(np.mean(signal**2))),
        }

    def spectrum(
        self,
        signal: list[float] | None = None,
        frequencies: list[float] | None = None,
        sample_rate: int = 44100,
    ) -> dict[str, Any]:
        if signal:
            arr = np.array(signal)
        elif frequencies:
            t = np.linspace(0, 1, sample_rate)
            arr = np.sum([np.sin(2 * np.pi * f * t) for f in frequencies], axis=0)
        else:
            arr = np.random.randn(sample_rate)

        fft = np.abs(np.fft.rfft(arr))
        freqs = np.fft.rfftfreq(len(arr), 1.0 / sample_rate)
        mask = freqs <= 20000
        fft_db = 20 * np.log10(fft[mask] + 1e-12)
        fft_db -= np.max(fft_db)
        peak_idx = np.argmax(fft[mask])
        return {
            "type": "spectrum",
            "frequency_bins": freqs[mask].tolist(),
            "magnitude_db": fft_db.tolist(),
            "peak_frequency": float(freqs[mask][peak_idx]),
            "peak_magnitude_db": float(fft_db[peak_idx]),
        }

    def field_pair(self, pattern: PatternType | str, **kwargs: Any) -> FieldPair:
        """Return the quadrature pair for a figure that is drawn as a field.

        The signal figures — lissajous, oscilloscope, spectrum — are drawn from
        the audio rather than computed on a grid, so they have no field pair and
        asking for one is refused rather than answered with something else.
        """

        name = str(pattern)
        builder = FIELD_BUILDERS.get(name)
        if builder is None:
            raise FieldError(f"{name!r} is not drawn as a field")
        kwargs.setdefault("resolution", self._res)
        return builder(**kwargs)

    def scpn_mapped_pattern(self, layer: int, phase: float = 0.0) -> dict[str, Any]:
        """Map SCPN layer to cymatics visualization."""
        layer_map = {
            1: (2, 3, 1.0),
            2: (3, 4, 2.0),
            3: (4, 5, 3.0),
            4: (5, 6, 4.0),
            5: (3, 7, 5.0),
            6: (4, 8, 6.0),
            7: (5, 9, 7.0),
            8: (6, 10, 8.0),
            9: (7, 11, 9.0),
            10: (8, 12, 10.0),
            11: (5, 13, 11.0),
            12: (6, 14, 12.0),
            13: (7, 15, 13.0),
            14: (8, 16, 14.0),
            15: (9, 17, 15.0),
            16: (10, 18, 16.0),
        }
        m, n, base = layer_map.get(layer, (3, 5, 1.0))
        pattern = self.chladni(m, n, frequency=base * 55.0)
        pattern["scpn_layer"] = layer
        pattern["phase"] = phase
        return pattern
