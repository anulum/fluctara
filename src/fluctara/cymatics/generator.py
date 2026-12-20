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
from typing import TYPE_CHECKING, Any

from pydantic import TypeAdapter

from fluctara.cymatics import reference, signals
from fluctara.cymatics.contracts import (
    MODEL_VERSION,
    ChladniRequest,
    FaradayRequest,
    LissajousRequest,
    OscilloscopeRequest,
    Phase,
    ResolutionRequest,
    SpectrumRequest,
)
from fluctara.cymatics.fields import FIELD_BUILDERS, FieldError, FieldPair

if TYPE_CHECKING:
    from fluctara_engine import (
        py_chladni_pattern as _rust_chladni,
    )
    from fluctara_engine import py_cymatics_model_version
    from fluctara_engine import (
        py_faraday_pattern as _rust_faraday,
    )
    from fluctara_engine import (
        py_lissajous_pattern as _rust_lissajous,
    )
else:
    try:
        from fluctara_engine import (
            py_chladni_pattern as _rust_chladni,
        )
        from fluctara_engine import py_cymatics_model_version
        from fluctara_engine import (
            py_faraday_pattern as _rust_faraday,
        )
        from fluctara_engine import (
            py_lissajous_pattern as _rust_lissajous,
        )
    except ImportError:
        _rust_chladni = None
        py_cymatics_model_version = None
        _rust_faraday = None
        _rust_lissajous = None

# An engine built for another model version is treated as absent.
_HAS_RUST = py_cymatics_model_version is not None and py_cymatics_model_version() == MODEL_VERSION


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
    """Generate bounded deterministic mathematical studies and declared tone examples.

    Notes
    -----
    Native geometry is admitted only at the same model version. Numerical
    output does not qualify a stimulus, confer sale rights or measure effects.
    Field-pair rendering has a separate contract and delivery restrictions.
    """

    def __init__(self, resolution: int = 128) -> None:
        """Set the validated grid width without allocating a field.

        Parameters
        ----------
        resolution : int
            Default square/polar width, integer from 8 to 256.
        """
        self._res = ResolutionRequest(resolution=resolution).resolution

    def _provenance(self, implementation: str | None = None) -> dict[str, str]:
        return {
            "model_version": MODEL_VERSION,
            "implementation": implementation or ("rust" if _HAS_RUST else "python-reference"),
        }

    def chladni(self, m: int = 3, n: int = 5, frequency: float = 440.0) -> dict[str, Any]:
        """Return a signed modal grid on inclusive unit x/y axes.

        Parameters
        ----------
        m : int
            Cosine modes from 1 to 20.
        n : int
            Cosine modes from 1 to 20.
        frequency : float
            Finite annotation from 0 to 20000, not material dispersion.

        Returns
        -------
        dict[str, Any]
            Row-y/column-x grid normalised by maximum absolute value, metadata
            and near-zero fraction. Equal modes have exactly zero values.

        Notes
        -----
        ``pydantic.ValidationError`` — If mode or finite-frequency constraints are
        violated.
        """
        req = ChladniRequest(resolution=self._res, m=m, n=n, frequency=frequency)
        flat = (
            _rust_chladni(self._res, req.n, req.m, req.frequency)
            if _HAS_RUST
            else reference.chladni_grid(self._res, req.m, req.n, req.frequency)
        )
        return {
            "type": "chladni",
            "m": req.m,
            "n": req.n,
            "frequency": req.frequency,
            "resolution": self._res,
            "data": [flat[i * self._res : (i + 1) * self._res] for i in range(self._res)],
            "nodal_fraction": sum(abs(value) < 0.05 for value in flat) / len(flat),
            **self._provenance(),
        }

    def faraday(
        self, frequency: float = 80.0, amplitude: float = 0.8, viscosity: float = 0.1
    ) -> dict[str, Any]:
        """Return the polar J0 artistic model with actual amplitude and damping.

        Parameters
        ----------
        frequency : float
            Finite radial control from 0 to 20000.
        amplitude : float
            Multiplier from 0 to 1; zero produces an exactly zero field.
        viscosity : float
            Dimensionless exponential damping from 0 to 100.

        Returns
        -------
        dict[str, Any]
            Signed theta-row/radius-column field and explicit model metadata.
            This is an artistic fixed-scale study, not a fluid solver.

        Notes
        -----
        ``pydantic.ValidationError`` — If finite or range constraints are violated.
        """
        req = FaradayRequest(
            resolution=self._res, frequency=frequency, amplitude=amplitude, viscosity=viscosity
        )
        unit = (
            _rust_faraday(self._res, req.frequency, req.viscosity)
            if _HAS_RUST
            else reference.faraday_grid(self._res, req.frequency, req.viscosity)
        )
        flat = [req.amplitude * value for value in unit]
        return {
            "type": "faraday",
            "frequency": req.frequency,
            "amplitude": req.amplitude,
            "viscosity": req.viscosity,
            "resolution": self._res,
            "data": [flat[i * self._res : (i + 1) * self._res] for i in range(self._res)],
            **self._provenance(),
        }

    def lissajous(
        self, freq_x: float = 3.0, freq_y: float = 4.0, phase: float = 0.0, n_points: int = 1000
    ) -> dict[str, Any]:
        """Return inclusive-turn Lissajous points with phase on x.

        Parameters
        ----------
        freq_x : float
            Positive cycles per parameter turn, at most 20000.
        freq_y : float
            Positive cycles per parameter turn, at most 20000.
        phase : float
            Finite x phase in radians within +/-1000000.
        n_points : int
            Count from 2 to 4096, including both endpoints.

        Returns
        -------
        dict[str, Any]
            Unit-bounded x/y arrays, parameters and model/implementation.

        Notes
        -----
        ``pydantic.ValidationError`` — If frequencies, phase or point count violate the
        shared bounds.
        """
        req = LissajousRequest(freq_x=freq_x, freq_y=freq_y, phase=phase, n_points=n_points)
        points = (
            _rust_lissajous(req.freq_x, req.freq_y, req.phase, req.n_points)
            if _HAS_RUST
            else reference.lissajous_points(req.freq_x, req.freq_y, req.phase, req.n_points)
        )
        return {
            "type": "lissajous",
            "freq_x": req.freq_x,
            "freq_y": req.freq_y,
            "phase": req.phase,
            "x": [point[0] for point in points],
            "y": [point[1] for point in points],
            **self._provenance(),
        }

    def oscilloscope(
        self,
        frequencies: list[float],
        amplitudes: list[float] | None = None,
        duration_ms: float = 50.0,
        sample_rate: int = 44100,
    ) -> dict[str, Any]:
        """Generate explicit tones on an exact excluded-endpoint sample clock.

        Parameters
        ----------
        frequencies : list[float]
            One to 32 finite nonnegative tones below Nyquist and <=20000 Hz.
        amplitudes : list[float] | None
            Exactly one signed weight per tone, from -1 to 1; default equal.
            Optional.
        duration_ms : float
            Positive finite milliseconds, at most 1000, containing >=2 samples.
        sample_rate : int
            Integer samples per second from 2 to 192000.

        Returns
        -------
        dict[str, Any]
            Actual generated samples, count/rate, peak/RMS and source metadata.

        Notes
        -----
        ``pydantic.ValidationError`` — If types, bounds, Nyquist or weight-count
        constraints are violated.
        """
        req = OscilloscopeRequest(
            frequencies=frequencies,
            amplitudes=amplitudes,
            duration_ms=duration_ms,
            sample_rate=sample_rate,
        )
        return {**signals.oscilloscope(req), **self._provenance("python-numpy")}

    def spectrum(
        self,
        signal: list[float] | None = None,
        frequencies: list[float] | None = None,
        sample_rate: int = 44100,
    ) -> dict[str, Any]:
        """Analyse exactly one explicit source, preserving silence without a peak.

        Parameters
        ----------
        signal : list[float] | None
            Two to 192000 finite PCM values from -32 to 32.
            Optional.
        frequencies : list[float] | None
            Alternative one-second example of one to 32 bounded tones below
            Nyquist. Supply signal or frequencies, never both or neither.
            Optional.
        sample_rate : int
            Integer samples per second from 2 to 192000.

        Returns
        -------
        dict[str, Any]
            Relative dB bins up to 20000 Hz, finite -240 dB floor and source.
            Silent input has null peak frequency and -240 dB peak magnitude.

        Notes
        -----
        ``pydantic.ValidationError`` — If input is absent, ambiguous, nonfinite or
        outside resource bounds.
        """
        req = SpectrumRequest(signal=signal, frequencies=frequencies, sample_rate=sample_rate)
        return {**signals.spectrum(req), **self._provenance("python-numpy")}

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
        """Return a known static modal mapping; phase is retained, unapplied annotation.

        Parameters
        ----------
        layer : int
            Known SCPN layer from 1 to 16, excluding booleans.
        phase : float
            Finite annotation within +/-1000000 radians; never changes the field.

        Returns
        -------
        dict[str, Any]
            The layer's signed modal study, annotated frequency and phase,
            with phase_applied false and the actual implementation provenance.

        Raises
        ------
        ValueError
            If the layer is unknown or not an integer.

        Notes
        -----
        ``pydantic.ValidationError`` — If the phase is nonfinite or outside the
        documented bounds.
        """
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
        if isinstance(layer, bool) or not isinstance(layer, int) or layer not in layer_map:
            raise ValueError("SCPN layer must be an integer from 1 to 16")
        phase = TypeAdapter(Phase).validate_python(phase)
        m, n, base = layer_map[layer]
        pattern = self.chladni(m, n, frequency=base * 55.0)
        pattern["scpn_layer"] = layer
        pattern["phase"] = phase
        pattern["phase_applied"] = False
        return pattern
