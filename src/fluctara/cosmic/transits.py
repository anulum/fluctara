# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Transits
"""Transits — aspects from currently-moving planets to a fixed natal chart.

A transit is an aspect between a transiting planet (its position on some later
date) and a natal planet (its frozen birth position). Whether the contact is
*applying* (tightening toward exact) or *separating* (loosening) is decided by
re-sampling the transiting planet a few hours later and checking whether the orb
shrank — which correctly handles retrograde motion without sign bookkeeping.

The natal positions and the transiting ephemeris both come from
:mod:`fluctara.cosmic.ephemeris` through :mod:`fluctara.cosmic.astrology`: apparent
longitudes of date from a JPL file or the documented approximate model. The
pairing/aspect arithmetic here is light and stays in Python.

DISCLAIMER: cultural/divinatory tradition, not science. The positions are astronomy;
the astrological reading is not. Not for clinical use.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import timedelta
from typing import TYPE_CHECKING

from fluctara.cosmic.astrology import ASPECT_DEFS, Planet, position_series

if TYPE_CHECKING:
    from datetime import datetime

    from fluctara.cosmic.astrology import PlanetPosition

# Bodies treated as "transiting" — the ten classical moving bodies. The lunar
# nodes and Chiron are excluded (they are points/slow and rarely read as transits).
TRANSITING: tuple[Planet, ...] = (
    Planet.SUN,
    Planet.MOON,
    Planet.MERCURY,
    Planet.VENUS,
    Planet.MARS,
    Planet.JUPITER,
    Planet.SATURN,
    Planet.URANUS,
    Planet.NEPTUNE,
    Planet.PLUTO,
)

# How far ahead to re-sample when deciding applying vs separating.
_APPLYING_PROBE = timedelta(hours=6)


@dataclass(frozen=True)
class Transit:
    """A single transiting-to-natal aspect contact.

    Attributes
    ----------
    transiting_planet : Planet
        The moving body.
    natal_planet : Planet
        The fixed natal body it aspects.
    aspect_type : str
        Aspect name (e.g. ``"trine"``).
    orb : float
        Absolute orb in degrees (0 = exact).
    applying : bool
        ``True`` if the contact is tightening, ``False`` if separating.
    days_to_exact : float
        Rough days until exact, from the transiting planet's daily motion
        (``0.0`` if the body is momentarily stationary).
    strength : float
        ``1 - orb / max_orb`` in ``[0, 1]``; 1 at exact.
    transit_longitude : float
        Transiting planet's ecliptic longitude on the transit date.
    natal_longitude : float
        Natal planet's ecliptic longitude.
    """

    transiting_planet: Planet
    natal_planet: Planet
    aspect_type: str
    orb: float
    applying: bool
    days_to_exact: float
    strength: float
    transit_longitude: float
    natal_longitude: float


def _separation(lon_a: float, lon_b: float) -> float:
    """Smallest angular separation between two longitudes, in ``[0, 180]``."""
    diff = abs(lon_a - lon_b) % 360.0
    return 360.0 - diff if diff > 180.0 else diff


def compute_transits(
    natal_positions: dict[Planet, PlanetPosition],
    transit_dt: datetime,
    orb_factor: float = 1.0,
) -> list[Transit]:
    """Find every transiting-to-natal aspect active on ``transit_dt``.

    Parameters
    ----------
    natal_positions : dict[Planet, PlanetPosition]
        The fixed natal positions (from ``all_positions`` at the birth moment).
    transit_dt : datetime
        The date/time to evaluate transiting positions at.
    orb_factor : float
        Scales the standard aspect orbs (``> 1`` widens, ``< 1`` tightens).

    Returns
    -------
    list[Transit]
        One entry per transiting planet × natal planet × aspect within orb,
        ordered by transiting planet then natal planet then aspect definition.
    """
    now, later = position_series([transit_dt, transit_dt + _APPLYING_PROBE]).positions
    transits = []
    for transiting in TRANSITING:
        current = now.get(transiting)
        if current is None:
            continue
        speed = abs(current.speed)
        for natal, natal_pos in natal_positions.items():
            separation = _separation(current.longitude, natal_pos.longitude)
            for aspect_type, (angle, base_orb) in ASPECT_DEFS.items():
                max_orb = base_orb * orb_factor
                orb = abs(separation - angle)
                if orb > max_orb:
                    continue
                later_pos = later.get(transiting)
                applying = False
                if later_pos is not None:
                    later_orb = abs(_separation(later_pos.longitude, natal_pos.longitude) - angle)
                    applying = later_orb < orb
                transits.append(
                    Transit(
                        transiting_planet=transiting,
                        natal_planet=natal,
                        aspect_type=aspect_type,
                        orb=round(orb, 2),
                        applying=applying,
                        days_to_exact=round(orb / speed, 2) if speed else 0.0,
                        strength=round(1.0 - orb / max_orb, 3),
                        transit_longitude=round(current.longitude, 2),
                        natal_longitude=round(natal_pos.longitude, 2),
                    )
                )
    return transits
