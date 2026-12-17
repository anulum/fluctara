# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Differential-privacy mechanism primitives
"""Calibrated differential-privacy primitives.

Single source of truth for DP noise calibration across the federated surfaces.
These replace the previous uncalibrated noise (a standard normal divided by
``ε·n`` labelled "Laplacian approximation") — noise without a sensitivity
contract carries no privacy guarantee at all.

* Laplace mechanism — Dwork & Roth (2014), *The Algorithmic Foundations of
  Differential Privacy*, Theorem 3.6: ``Lap(Δ₁/ε)`` noise per coordinate on a
  query with L1 sensitivity ``Δ₁`` yields pure ``ε``-DP.
* Analytic Gaussian mechanism — Balle & Wang (2018), *Improving the Gaussian
  Mechanism for Differential Privacy: Analytical Calibration and Optimal
  Denoising* (ICML), Theorem 8. Exact for every ``ε > 0``, unlike the
  classical ``σ = Δ₂·√(2·ln(1.25/δ))/ε`` bound which is valid only for
  ``ε < 1``.
* Norm clipping bounds the sensitivity contract both mechanisms require.

The Rust path (``fluctara_engine``) is authoritative; the pure-Python floor
implements the identical bisection against ``fluctara.stats.normal_cdf`` so
both backends agree to the calibration tolerance.

Rust path: ``py_analytic_gaussian_sigma``, ``py_clip_l1``, ``py_clip_l2``.
"""

from __future__ import annotations

import math
import random
from collections.abc import Sequence
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from fluctara_engine import (
        py_analytic_gaussian_sigma as _rust_analytic_gaussian_sigma,
    )
    from fluctara_engine import (
        py_clip_l1 as _rust_clip_l1,
    )
    from fluctara_engine import (
        py_clip_l2 as _rust_clip_l2,
    )
else:
    try:
        from fluctara_engine import (
            py_analytic_gaussian_sigma as _rust_analytic_gaussian_sigma,
        )
        from fluctara_engine import (
            py_clip_l1 as _rust_clip_l1,
        )
        from fluctara_engine import (
            py_clip_l2 as _rust_clip_l2,
        )
    except ImportError:
        _rust_analytic_gaussian_sigma = None
        _rust_clip_l1 = None
        _rust_clip_l2 = None

_HAS_RUST = _rust_analytic_gaussian_sigma is not None

__all__ = [
    "add_gaussian_noise",
    "add_laplace_noise",
    "analytic_gaussian_sigma",
    "clip_l1",
    "clip_l2",
    "laplace_scale",
    "sample_laplace",
]

_SIGMA_REL_TOL = 1e-12
_CALIBRATION_MAX_ITER = 200
_EPSILON_MAX = 500.0


def _sanitise(values: Sequence[float]) -> list[float]:
    """Zero non-finite coordinates so a hostile input cannot poison the norm."""
    return [v if math.isfinite(v) else 0.0 for v in values]


def clip_l1(values: Sequence[float], bound: float) -> list[float]:
    """Project ``values`` onto the L1 ball of radius ``bound``.

    Parameters
    ----------
    values : Sequence[float]
        Vector to clip; non-finite coordinates are zeroed first.
    bound : float
        Clip radius. A non-positive or non-finite bound yields the zero
        vector (the only point in a degenerate ball).

    Returns
    -------
    list[float]
        The vector, rescaled iff its L1 norm exceeds ``bound``.
    """
    if _HAS_RUST:
        return [float(v) for v in _rust_clip_l1(list(values), bound)]
    v = _sanitise(values)
    if not (math.isfinite(bound) and bound > 0.0):
        return [0.0] * len(v)
    norm = sum(abs(x) for x in v)
    if norm <= bound:
        return v
    s = bound / norm
    return [x * s for x in v]


def clip_l2(values: Sequence[float], bound: float) -> list[float]:
    """Project ``values`` onto the L2 ball of radius ``bound``.

    Parameters
    ----------
    values : Sequence[float]
        Vector to clip; non-finite coordinates are zeroed first.
    bound : float
        Clip radius. A non-positive or non-finite bound yields the zero
        vector.

    Returns
    -------
    list[float]
        The vector, rescaled iff its L2 norm exceeds ``bound``.
    """
    if _HAS_RUST:
        return [float(v) for v in _rust_clip_l2(list(values), bound)]
    v = _sanitise(values)
    if not (math.isfinite(bound) and bound > 0.0):
        return [0.0] * len(v)
    norm = math.sqrt(sum(x * x for x in v))
    if norm <= bound:
        return v
    s = bound / norm
    return [x * s for x in v]


def laplace_scale(epsilon: float, sensitivity: float) -> float:
    """Laplace noise scale ``b = Δ₁/ε`` for a pure ``ε``-DP release.

    Parameters
    ----------
    epsilon : float
        Privacy budget; must be finite and positive.
    sensitivity : float
        L1 sensitivity ``Δ₁`` of the query; must be finite and positive.

    Returns
    -------
    float
        The per-coordinate noise scale (Dwork & Roth 2014, Theorem 3.6).

    Raises
    ------
    ValueError
        If ``epsilon`` or ``sensitivity`` is outside its domain.
    """
    if not (math.isfinite(epsilon) and epsilon > 0.0):
        raise ValueError("laplace_scale: epsilon must be finite and positive")
    if not (math.isfinite(sensitivity) and sensitivity > 0.0):
        raise ValueError("laplace_scale: sensitivity must be finite and positive")
    return sensitivity / epsilon


def analytic_gaussian_sigma(epsilon: float, delta: float, sensitivity: float) -> float:
    """Minimal Gaussian σ for an ``(ε, δ)``-DP release (Balle & Wang 2018).

    Solves the Theorem 8 characterisation
    ``Φ(Δ/(2σ) − εσ/Δ) − e^ε·Φ(−Δ/(2σ) − εσ/Δ) ≤ δ`` by bisection on the
    monotone privacy profile, so the returned σ is exact for every
    ``ε ∈ (0, 500]`` — no ``ε < 1`` restriction.

    Parameters
    ----------
    epsilon : float
        Privacy budget; finite, positive, at most 500.
    delta : float
        Failure probability in ``(0, 1)``.
    sensitivity : float
        L2 sensitivity ``Δ₂`` of the query; finite and positive.

    Returns
    -------
    float
        The minimal noise standard deviation satisfying ``(ε, δ)``-DP.

    Raises
    ------
    ValueError
        If any parameter is outside its domain.
    """
    if _HAS_RUST:
        return float(_rust_analytic_gaussian_sigma(epsilon, delta, sensitivity))
    if not (math.isfinite(epsilon) and 0.0 < epsilon <= _EPSILON_MAX):
        raise ValueError("analytic_gaussian_sigma: epsilon out of domain")
    if not (0.0 < delta < 1.0):
        raise ValueError("analytic_gaussian_sigma: delta out of domain")
    if not (math.isfinite(sensitivity) and sensitivity > 0.0):
        raise ValueError("analytic_gaussian_sigma: sensitivity out of domain")
    from fluctara.stats import normal_cdf  # noqa: PLC0415 — floor import only when Rust absent

    def profile(sigma: float) -> float:
        a = sensitivity / (2.0 * sigma) - epsilon * sigma / sensitivity
        b = -sensitivity / (2.0 * sigma) - epsilon * sigma / sensitivity
        return normal_cdf(a) - math.exp(epsilon) * normal_cdf(b)

    hi = max(sensitivity, sensitivity / epsilon)
    iters = 0
    while profile(hi) > delta:
        hi *= 2.0
        iters += 1
        if iters > _CALIBRATION_MAX_ITER:
            raise ValueError("analytic_gaussian_sigma: bracketing failed")
    lo = 0.0
    for _ in range(_CALIBRATION_MAX_ITER):
        if (hi - lo) <= _SIGMA_REL_TOL * hi:
            break
        mid = 0.5 * (lo + hi)
        if profile(mid) > delta:
            lo = mid
        else:
            hi = mid
    return hi


def sample_laplace(scale: float, rng: random.Random | None = None) -> float:
    """Draw one ``Laplace(0, scale)`` sample by inverse-CDF transform.

    Parameters
    ----------
    scale : float
        Noise scale ``b``; must be finite and positive.
    rng : random.Random or None
        Explicit generator for reproducible tests; OS-backed randomness when ``None``.

    Returns
    -------
    float
        A Laplace-distributed sample. The ``u = 0`` endpoint is clamped so
        the transform never returns ``−inf``.

    Raises
    ------
    ValueError
        If ``scale`` is outside its domain.
    """
    if not (math.isfinite(scale) and scale > 0.0):
        raise ValueError("sample_laplace: scale must be finite and positive")
    u = (rng if rng is not None else random.SystemRandom()).random()
    if u < 0.5:
        return scale * math.log(max(2.0 * u, 5e-324))
    return -scale * math.log(2.0 * (1.0 - u))


def add_laplace_noise(
    values: Sequence[float], scale: float, rng: random.Random | None = None
) -> list[float]:
    """Add independent ``Laplace(0, scale)`` noise to every coordinate.

    Parameters
    ----------
    values : Sequence[float]
        Released query answer (already clipped/aggregated).
    scale : float
        Per-coordinate noise scale from :func:`laplace_scale`.
    rng : random.Random or None
        Explicit generator for reproducible tests; OS-backed randomness when ``None``.

    Returns
    -------
    list[float]
        The noised release.
    """
    return [v + sample_laplace(scale, rng) for v in values]


def add_gaussian_noise(
    values: Sequence[float], sigma: float, rng: random.Random | None = None
) -> list[float]:
    """Add independent ``N(0, σ²)`` noise to every coordinate.

    Parameters
    ----------
    values : Sequence[float]
        Released query answer (already clipped/aggregated).
    sigma : float
        Noise standard deviation from :func:`analytic_gaussian_sigma`.
    rng : random.Random or None
        Explicit generator for reproducible tests; OS-backed randomness when ``None``.

    Returns
    -------
    list[float]
        The noised release.

    Raises
    ------
    ValueError
        If ``sigma`` is outside its domain.
    """
    if not (math.isfinite(sigma) and sigma > 0.0):
        raise ValueError("add_gaussian_noise: sigma must be finite and positive")
    # A fresh default generator keeps cached Gaussian pairs local to this release.
    gauss = (rng if rng is not None else random.SystemRandom()).gauss
    return [v + gauss(0.0, sigma) for v in values]
