# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — LSL electrode positions
"""Convert optional LSL electrode positions independently of the measured signal."""

from __future__ import annotations

import math

# Case-sensitive electrode <location><unit> symbol scales to millimetres.
# Exact match ONLY (never case-folded) so miscased symbols like "M" or "CM" fail closed.
_LOCATION_SYMBOL_SCALE_MM: dict[str, float] = {
    "": 1.0,
    "mm": 1.0,
    "cm": 10.0,
    "m": 1000.0,
}

# Case-insensitive spelled-out electrode <location><unit> names to millimetres.
_LOCATION_SPELLED_SCALE_MM: dict[str, float] = {
    "millimetre": 1.0,
    "millimetres": 1.0,
    "millimeter": 1.0,
    "millimeters": 1.0,
    "centimetre": 10.0,
    "centimetres": 10.0,
    "centimeter": 10.0,
    "centimeters": 10.0,
    "metre": 1000.0,
    "metres": 1000.0,
    "meter": 1000.0,
    "meters": 1000.0,
}


def location_unit_scale_mm(raw_unit: str) -> float | None:
    """Resolve a coordinate unit without assuming that an unknown symbol means millimetres.

    Parameters
    ----------
    raw_unit : str
        The electrode position unit. An absent or blank unit denotes millimetres.

    Returns
    -------
    float | None
        The multiplier for a supported symbol or metric name, otherwise ``None``.
    """
    token = raw_unit.strip()
    scale = _LOCATION_SYMBOL_SCALE_MM.get(token)
    if scale is not None:
        return scale
    return _LOCATION_SPELLED_SCALE_MM.get(token.casefold())


def scale_location_mm(
    coordinates: tuple[float, float, float], scale: float
) -> tuple[float, float, float] | None:
    """Convert a complete position and check the result for overflow.

    Parameters
    ----------
    coordinates : tuple[float, float, float]
        The three declared coordinates in X, Y, Z order.
    scale : float
        Millimetres per declared unit.

    Returns
    -------
    tuple[float, float, float] | None
        The position in millimetres, or ``None`` if any component is non-finite.
    """
    x, y, z = coordinates
    converted = (x * scale, y * scale, z * scale)
    if not all(math.isfinite(value) for value in converted):
        return None
    return converted
