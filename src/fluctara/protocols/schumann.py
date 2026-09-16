# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Schumann resonance modes
"""The Schumann resonance modes, in one place, with the spread the literature reports.

Four modules carried their own list, and they disagreed: one used 7.83, 14.1, 20.3, 26.4, 32.5,
39.0 and 45.0 Hz, two used 7.83, 14.3, 20.8, 27.3 and 33.8 Hz, and a fourth kept only the
fundamental. Both sets appear in print, because a measured peak moves with the station, the
day-night cycle and solar activity; what was wrong was holding two of them as if each were the
value.

Each mode here carries the value commonly quoted for it and the range published peaks fall in, so
a caller can use one number without forgetting it is the centre of a spread. Playing a tone at one
of these frequencies is entrainment practice; the resonance's own field is of the order of a
picotesla and no effect of exposure is claimed here.

Sources: Schumann (1952) predicted the modes; Balser and Wagner (1960) first measured them;
Nickolaenko and Hayakawa, *Resonances in the Earth-Ionosphere Cavity* (2002), report the peak
values and their variation.
"""

from __future__ import annotations

from dataclasses import dataclass

#: What every value in this module rests on.
SCHUMANN_SOURCE = (
    "Schumann 1952 (prediction); Balser & Wagner 1960 (first measurement); "
    "Nickolaenko & Hayakawa 2002, Resonances in the Earth-Ionosphere Cavity (peak values)"
)


@dataclass(frozen=True)
class SchumannMode:
    """One resonance mode: the value usually quoted, and the spread reported for it.

    Attributes
    ----------
    order : int
        Mode number, one for the fundamental.
    frequency_hz : float
        The value commonly quoted for this mode.
    published_range_hz : tuple[float, float]
        Lowest and highest peak the literature reports for it across stations and analyses.
    """

    order: int
    frequency_hz: float
    published_range_hz: tuple[float, float]


#: The five modes with published peak values; higher modes exist but are quoted less consistently.
SCHUMANN_MODES: tuple[SchumannMode, ...] = (
    SchumannMode(1, 7.83, (7.6, 8.0)),
    SchumannMode(2, 14.3, (14.1, 14.3)),
    SchumannMode(3, 20.8, (20.3, 20.8)),
    SchumannMode(4, 27.3, (26.3, 27.3)),
    SchumannMode(5, 33.8, (32.5, 33.8)),
)

#: The fundamental, which several surfaces quote on its own.
SCHUMANN_FUNDAMENTAL_HZ = SCHUMANN_MODES[0].frequency_hz

#: Every mode's quoted frequency, in order.
SCHUMANN_HARMONICS_HZ: tuple[float, ...] = tuple(mode.frequency_hz for mode in SCHUMANN_MODES)


def mode(order: int) -> SchumannMode | None:
    """Return the mode of that order, or ``None`` when it is not one of the published five."""
    for entry in SCHUMANN_MODES:
        if entry.order == order:
            return entry
    return None
