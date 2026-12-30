# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Reference cymatics geometry
"""Documented signed modal, polar J0 and inclusive Lissajous reference models."""

from __future__ import annotations

import numpy as np

from fluctara.constants import SPEED_OF_SOUND_AIR_M_S
from fluctara.cymatics.contracts import ChladniRequest, FaradayRequest, LissajousRequest


def chladni_grid(resolution: int, m: int, n: int, frequency: float) -> list[float]:
    """Return a signed modal grid on inclusive unit x/y axes.

    Parameters
    ----------
    resolution : int
        Grid width from 8 to 256; rows are y and columns are x.
    m : int
        Cosine mode numbers from 1 to 20.
    n : int
        Cosine mode numbers from 1 to 20.
    frequency : float
        Finite annotation from 0 to 20000, independent of the modal field.

    Returns
    -------
    list[float]
        Row-major normalised modal difference; equal modes remain zero.

    Notes
    -----
    ``pydantic.ValidationError`` — If finite, integer or allocation bounds are
    violated.
    """
    req = ChladniRequest(resolution=resolution, m=m, n=n, frequency=frequency)
    axis = np.linspace(0.0, 1.0, req.resolution)
    a = np.cos(req.m * np.pi * axis)
    b = np.cos(req.n * np.pi * axis)
    field = np.outer(b, a) - np.outer(a, b)
    peak = float(np.max(np.abs(field)))
    if peak > 0:
        field /= peak
    values: list[float] = field.ravel().tolist()
    return values


def faraday_grid(resolution: int, frequency: float, damping: float) -> list[float]:
    """Return a signed polar J0 artistic study at unit amplitude.

    Parameters
    ----------
    resolution : int
        Width from 8 to 256, theta rows and radius columns.
    frequency : float
        Finite artistic radial control from 0 to 20000.
    damping : float
        Dimensionless exponential damping from 0 to 100.

    Returns
    -------
    list[float]
        Inclusive polar field J0(2*pi*frequency*10*r/343)*cos(3*theta)
        multiplied by exp(-damping*r). This is not measured fluid motion.

    Notes
    -----
    ``pydantic.ValidationError`` — If finite or allocation bounds are violated.
    """
    from scipy.special import j0

    req = FaradayRequest(
        resolution=resolution, frequency=frequency, viscosity=damping, amplitude=1.0
    )
    radius = np.linspace(0.0, 1.0, req.resolution)
    theta = np.linspace(0.0, 2.0 * np.pi, req.resolution)
    radial = j0(2.0 * np.pi * req.frequency * 10.0 * radius / SPEED_OF_SOUND_AIR_M_S)
    radial *= np.exp(-req.viscosity * radius)
    field = np.outer(np.cos(3.0 * theta), radial)
    values: list[float] = field.ravel().tolist()
    return values


def lissajous_points(
    freq_x: float, freq_y: float, phase: float, n_points: int
) -> list[tuple[float, float]]:
    """Return inclusive-turn points with phase on the x sinusoid.

    Parameters
    ----------
    freq_x : float
        Positive cycles per parameter turn, at most 20000.
    freq_y : float
        Positive cycles per parameter turn, at most 20000.
    phase : float
        Finite x phase in radians within +/-1000000.
    n_points : int
        Count from 2 to 4096, including t=0 and t=2*pi.

    Returns
    -------
    list[tuple[float, float]]
        Bounded (x,y) pairs, x=sin(freq_x*t+phase), y=sin(freq_y*t).

    Notes
    -----
    ``pydantic.ValidationError`` — If finite, frequency, phase or point-count bounds
    are violated.
    """
    req = LissajousRequest(freq_x=freq_x, freq_y=freq_y, phase=phase, n_points=n_points)
    parameter = np.linspace(0.0, 2.0 * np.pi, req.n_points)
    x = np.sin(req.freq_x * parameter + req.phase)
    y = np.sin(req.freq_y * parameter)
    return list(zip(x.tolist(), y.tolist(), strict=True))
