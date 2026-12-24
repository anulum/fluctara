# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Chaos attractor NumPy floor
"""NumPy fallback for the strange-attractor chaos modulators.

Mirrors fluctara-rs/crates/fluctara-audio/src/chaos.rs so chaos-modulated
entrainment works on deployments without the compiled Rust extension. The eight
attractors, the RK4 integrator, the ``0.5x + 0.3y + 0.2z`` projection and the
``amp * max(0, 1 + intensity * chaos/20)`` amplitude law are bit-for-bit the same
recipe as the Rust kernel (floating-point rounding aside); the chaotic trajectory
is inherently sequential, so it is a Python loop while the carrier synthesis is
vectorised.
"""

from __future__ import annotations

import math
from collections.abc import Callable
from typing import Any

import numpy as np
import numpy.typing as npt

#: Absolute coordinate ceiling matching ``fluctara_audio::chaos::MAX_CHAOS_STATE_COORD``.
MAX_STATE_COORD: float = 1.0e6

#: Symmetry-breaking in-basin default initial states mirrored from ``chaos.rs``.
DEFAULT_INITIAL_STATES: dict[str, tuple[float, float, float]] = {
    "lorenz": (1.0, 1.0, 1.0),
    "rossler": (1.0, 1.0, 1.0),
    "chen": (1.0, 1.0, 1.0),
    "sprott": (0.63, 0.47, -0.54),
    "chua": (0.7, 0.0, 0.0),
    "halvorsen": (-1.48, -1.51, 2.04),
    "thomas": (1.1, 1.1, -0.01),
    "aizawa": (0.1, 0.0, 0.0),
}

#: Documented per-attractor RK4 stability ceilings mirrored from ``chaos.rs``.
MAX_STABLE_DT: dict[str, float] = {
    "lorenz": 0.05,
    "rossler": 0.10,
    "chen": 0.025,
    "sprott": 0.20,
    "chua": 0.25,
    "halvorsen": 0.08,
    "thomas": 0.25,
    "aizawa": 0.25,
}


class ChaosDivergence(ValueError):
    """An attractor left finite bounds or exceeded its stability ceiling at the requested step."""


def _rust_chaos_class() -> Any | None:
    """Return ``RustChaosEngine`` when the compiled extension is active, else ``None``."""
    from fluctara.audio.synthesizer import engine_class

    return engine_class("RustChaosEngine")


def _require_attractor(attractor_type: str) -> str:
    """Normalise via ASCII-only lowering and validate an attractor name or raise ``ValueError``.

    Matches the compiled ``RustChaosEngine`` parser (``str::to_ascii_lowercase``), so
    non-ASCII Unicode casefolds such as ``"roßler"`` or ``"ſprott"`` are rejected on both
    runtimes.
    """
    if not attractor_type.isascii():
        raise ValueError(f"unknown attractor type: {attractor_type!r}")
    normalised = attractor_type.lower()
    if normalised not in _ATTRACTORS:
        raise ValueError(f"unknown attractor type: {attractor_type!r}")
    return normalised


def default_initial_state(attractor_type: str) -> tuple[float, float, float]:
    """Return the symmetry-breaking default initial state for ``attractor_type``.

    Delegates to the compiled ``RustChaosEngine`` single source of truth when available,
    falling back to :data:`DEFAULT_INITIAL_STATES` on pure-NumPy deployments.
    """
    name = _require_attractor(attractor_type)
    rust_cls = _rust_chaos_class()
    if rust_cls is not None and hasattr(rust_cls, "default_initial_state"):
        x, y, z = rust_cls.default_initial_state(name)
        return (float(x), float(y), float(z))
    return DEFAULT_INITIAL_STATES[name]


def max_stable_dt(attractor_type: str) -> float:
    """Return the maximum stable RK4 step ``dt`` for ``attractor_type``.

    Delegates to the compiled ``RustChaosEngine`` single source of truth when available,
    falling back to :data:`MAX_STABLE_DT` on pure-NumPy deployments.
    """
    name = _require_attractor(attractor_type)
    rust_cls = _rust_chaos_class()
    if rust_cls is not None and hasattr(rust_cls, "max_stable_dt"):
        return float(rust_cls.max_stable_dt(name))
    return MAX_STABLE_DT[name]


def _is_bounded_finite(x: float, y: float, z: float) -> bool:
    """Return ``True`` when all three coordinates are finite within :data:`MAX_STATE_COORD`."""
    return (
        math.isfinite(x)
        and math.isfinite(y)
        and math.isfinite(z)
        and abs(x) <= MAX_STATE_COORD
        and abs(y) <= MAX_STATE_COORD
        and abs(z) <= MAX_STATE_COORD
    )


def _divergence_message(attractor_type: str, dt: float) -> str:
    """Build the canonical fail-closed divergence message for ``attractor_type`` and ``dt``."""
    return f"the {attractor_type} attractor diverges at dt={dt:g}; use a smaller step"


# Each attractor maps state (x, y, z) → derivative (dx, dy, dz), with the same
# constants as chaos.rs::derivatives.
_Deriv = Callable[[float, float, float], tuple[float, float, float]]


def _lorenz(x: float, y: float, z: float) -> tuple[float, float, float]:
    """Evaluate the Lorenz derivatives with sigma 10, rho 28 and beta 8/3."""
    return 10.0 * (y - x), x * (28.0 - z) - y, x * y - (8.0 / 3.0) * z


def _rossler(x: float, y: float, z: float) -> tuple[float, float, float]:
    """Compute the Rössler flow with a and b set to 0.2 and c set to 5.7."""
    return -y - z, x + 0.2 * y, 0.2 + z * (x - 5.7)


def _chen(x: float, y: float, z: float) -> tuple[float, float, float]:
    """Evaluate the Chen system using parameters 35, 3 and 28."""
    a, b, c = 35.0, 3.0, 28.0
    return a * (y - x), (c - a) * x - x * z + c * y, x * y - b * z


def _sprott(x: float, y: float, z: float) -> tuple[float, float, float]:
    """Return the Sprott derivatives with quadratic coupling and parameters 2.07 and 1.79."""
    a, b = 2.07, 1.79
    return y + a * x * y + x * z, 1.0 - b * x * x + y * z, x - x * x - y * y


def _chua(x: float, y: float, z: float) -> tuple[float, float, float]:
    """Compute the Chua circuit derivatives using the piecewise linear diode response."""
    alpha, beta, m0, m1 = 15.6, 28.0, -1.143, -0.714
    h = m1 * x + 0.5 * (m0 - m1) * (abs(x + 1.0) - abs(x - 1.0))
    return alpha * (y - x - h), x - y + z, -beta * y


def _halvorsen(x: float, y: float, z: float) -> tuple[float, float, float]:
    """Evaluate the cyclic Halvorsen flow with damping coefficient 1.89."""
    a = 1.89
    return (
        -a * x - 4.0 * y - 4.0 * z - y * y,
        -a * y - 4.0 * z - 4.0 * x - z * z,
        -a * z - 4.0 * x - 4.0 * y - x * x,
    )


def _thomas(x: float, y: float, z: float) -> tuple[float, float, float]:
    """Compute the Thomas derivatives with cyclic sine coupling and linear damping."""
    b = 0.208186
    return math.sin(y) - b * x, math.sin(z) - b * y, math.sin(x) - b * z


def _aizawa(x: float, y: float, z: float) -> tuple[float, float, float]:
    """Return the Aizawa flow derivatives including the cubic terms in x and z."""
    a, b, c, d, e, f = 0.95, 0.7, 0.6, 3.5, 0.25, 0.1
    return (
        (z - b) * x - d * y,
        d * x + (z - b) * y,
        c + a * z - z * z * z / 3.0 - (x * x + y * y) * (1.0 + e * z) + f * z * x * x * x,
    )


_ATTRACTORS: dict[str, _Deriv] = {
    "lorenz": _lorenz,
    "rossler": _rossler,
    "chen": _chen,
    "sprott": _sprott,
    "chua": _chua,
    "halvorsen": _halvorsen,
    "thomas": _thomas,
    "aizawa": _aizawa,
}


class ChaosTrajectory:
    """One RK4 trajectory read in consecutive pieces; ``take`` continues where it stopped."""

    def __init__(
        self,
        attractor_type: str,
        dt: float,
        initial_state: tuple[float, float, float] | None,
    ) -> None:
        """Start ``attractor_type`` at ``initial_state`` or its symmetry-breaking basin default.

        Raises :class:`ChaosDivergence` when ``dt`` is non-finite, non-positive or exceeds
        :func:`max_stable_dt`, or when ``initial_state`` is outside :data:`MAX_STATE_COORD`.
        """
        name = _require_attractor(attractor_type)
        self._name = name
        self._deriv = _ATTRACTORS[name]
        h = float(dt)
        if not math.isfinite(h) or h <= 0.0 or h > max_stable_dt(name):
            raise ChaosDivergence(_divergence_message(name, h))
        self._h = h
        self._default_state = default_initial_state(name)
        if initial_state is not None:
            x, y, z = float(initial_state[0]), float(initial_state[1]), float(initial_state[2])
            if not _is_bounded_finite(x, y, z):
                raise ChaosDivergence(_divergence_message(name, h))
            self._x, self._y, self._z = x, y, z
        else:
            self._x, self._y, self._z = self._default_state

    def take(self, n: int) -> npt.NDArray[np.float64]:
        """Advance ``n`` steps and return each ``0.5x + 0.3y + 0.2z`` projection.

        Raises :class:`ChaosDivergence` and restores the finite default state if any step
        becomes non-finite or leaves :data:`MAX_STATE_COORD`.
        """
        deriv, h = self._deriv, self._h
        x, y, z = self._x, self._y, self._z
        vals = np.empty(n, dtype=np.float64)
        for i in range(n):
            k1x, k1y, k1z = deriv(x, y, z)
            k2x, k2y, k2z = deriv(x + h * 0.5 * k1x, y + h * 0.5 * k1y, z + h * 0.5 * k1z)
            k3x, k3y, k3z = deriv(x + h * 0.5 * k2x, y + h * 0.5 * k2y, z + h * 0.5 * k2z)
            k4x, k4y, k4z = deriv(x + h * k3x, y + h * k3y, z + h * k3z)
            nx = x + (h / 6.0) * (k1x + 2.0 * k2x + 2.0 * k3x + k4x)
            ny = y + (h / 6.0) * (k1y + 2.0 * k2y + 2.0 * k3y + k4y)
            nz = z + (h / 6.0) * (k1z + 2.0 * k2z + 2.0 * k3z + k4z)
            if not _is_bounded_finite(nx, ny, nz):
                self._x, self._y, self._z = self._default_state
                raise ChaosDivergence(_divergence_message(self._name, h))
            x, y, z = nx, ny, nz
            vals[i] = 0.5 * x + 0.3 * y + 0.2 * z
        self._x, self._y, self._z = x, y, z
        return vals


def chaos_trajectory(
    attractor_type: str,
    dt: float,
    initial_state: tuple[float, float, float] | None,
    n: int,
) -> npt.NDArray[np.float64]:
    """RK4-integrated ``0.5x + 0.3y + 0.2z`` projection, one value per sample."""
    return ChaosTrajectory(attractor_type, dt, initial_state).take(n)


def chaos_modulation(
    attractor_type: str,
    dt: float,
    initial_state: tuple[float, float, float] | None,
    n: int,
) -> npt.NDArray[np.float32]:
    """Min-max normalise the trajectory to [-1, 1] (matches ``ChaosEngine::generate_modulation``).

    Refuses over-ceiling ``dt`` with :class:`ChaosDivergence` and fails closed to finite zeros
    if a runtime step diverges from an extreme initial state.
    """
    trajectory = ChaosTrajectory(attractor_type, dt, initial_state)
    if n <= 0:
        return np.zeros(0, dtype=np.float32)
    try:
        vals = trajectory.take(n)
    except ChaosDivergence:
        return np.zeros(n, dtype=np.float32)
    lo = float(vals.min())
    hi = float(vals.max())
    rng = hi - lo
    if not math.isfinite(rng) or rng <= 1e-9:
        return np.zeros(n, dtype=np.float32)
    return (2.0 * (vals - lo) / rng - 1.0).astype(np.float32)


def chaos_amplitude(
    attractor_type: str,
    dt: float,
    initial_state: tuple[float, float, float] | None,
    amplitude: float,
    intensity: float,
    n: int,
) -> npt.NDArray[np.float64]:
    """Per-sample amplitude law used by the chaos-modulated beat generators."""
    vals = chaos_trajectory(attractor_type, dt, initial_state, n)
    return amplitude * np.maximum(0.0, 1.0 + intensity * (vals / 20.0))
