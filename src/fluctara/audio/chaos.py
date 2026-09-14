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

import numpy as np
import numpy.typing as npt

# Each attractor maps state (x, y, z) → derivative (dx, dy, dz), with the same
# constants as chaos.rs::derivatives.
_Deriv = Callable[[float, float, float], tuple[float, float, float]]


def _lorenz(x: float, y: float, z: float) -> tuple[float, float, float]:
    return 10.0 * (y - x), x * (28.0 - z) - y, x * y - (8.0 / 3.0) * z


def _rossler(x: float, y: float, z: float) -> tuple[float, float, float]:
    return -y - z, x + 0.2 * y, 0.2 + z * (x - 5.7)


def _chen(x: float, y: float, z: float) -> tuple[float, float, float]:
    a, b, c = 35.0, 3.0, 28.0
    return a * (y - x), (c - a) * x - x * z + c * y, x * y - b * z


def _sprott(x: float, y: float, z: float) -> tuple[float, float, float]:
    a, b = 2.07, 1.79
    return y + a * x * y + x * z, 1.0 - b * x * x + y * z, x - x * x - y * y


def _chua(x: float, y: float, z: float) -> tuple[float, float, float]:
    alpha, beta, m0, m1 = 15.6, 28.0, -1.143, -0.714
    h = m1 * x + 0.5 * (m0 - m1) * (abs(x + 1.0) - abs(x - 1.0))
    return alpha * (y - x - h), x - y + z, -beta * y


def _halvorsen(x: float, y: float, z: float) -> tuple[float, float, float]:
    a = 1.89
    return (
        -a * x - 4.0 * y - 4.0 * z - y * y,
        -a * y - 4.0 * z - 4.0 * x - z * z,
        -a * z - 4.0 * x - 4.0 * y - x * x,
    )


def _thomas(x: float, y: float, z: float) -> tuple[float, float, float]:
    b = 0.208186
    return math.sin(y) - b * x, math.sin(z) - b * y, math.sin(x) - b * z


def _aizawa(x: float, y: float, z: float) -> tuple[float, float, float]:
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
        """Start the trajectory of ``attractor_type`` at ``initial_state`` (default 1, 1, 1)."""
        try:
            self._deriv = _ATTRACTORS[attractor_type.lower()]
        except KeyError as exc:
            raise ValueError(f"unknown attractor type: {attractor_type!r}") from exc
        self._h = float(dt)
        self._x, self._y, self._z = initial_state if initial_state is not None else (1.0, 1.0, 1.0)

    def take(self, n: int) -> npt.NDArray[np.float64]:
        """Advance ``n`` steps and return each ``0.5x + 0.3y + 0.2z`` projection."""
        deriv, h = self._deriv, self._h
        x, y, z = self._x, self._y, self._z
        vals = np.empty(n, dtype=np.float64)
        for i in range(n):
            k1x, k1y, k1z = deriv(x, y, z)
            k2x, k2y, k2z = deriv(x + h * 0.5 * k1x, y + h * 0.5 * k1y, z + h * 0.5 * k1z)
            k3x, k3y, k3z = deriv(x + h * 0.5 * k2x, y + h * 0.5 * k2y, z + h * 0.5 * k2z)
            k4x, k4y, k4z = deriv(x + h * k3x, y + h * k3y, z + h * k3z)
            x += (h / 6.0) * (k1x + 2.0 * k2x + 2.0 * k3x + k4x)
            y += (h / 6.0) * (k1y + 2.0 * k2y + 2.0 * k3y + k4y)
            z += (h / 6.0) * (k1z + 2.0 * k2z + 2.0 * k3z + k4z)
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
    """Min-max normalise the trajectory to [-1, 1] (matches generate_modulation)."""
    vals = chaos_trajectory(attractor_type, dt, initial_state, n)
    lo = float(vals.min()) if n else 0.0
    hi = float(vals.max()) if n else 0.0
    rng = hi - lo
    if rng <= 1e-9:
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
