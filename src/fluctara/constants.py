# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Physical constants and the numerical contract
"""Physical constants used by Fluctara, each taken from one named source.

Every physical constant the package uses is defined here once; modules import it rather
than typing the number. Exact constants carry the value their defining body fixes:

* the speed of light and the standard acceleration of gravity are exact SI values, as
  listed in the CODATA 2022 recommended values;
* the astronomical unit is the exact length fixed by IAU 2012 Resolution B2.

Derived constants are computed from those values, never typed, so they cannot drift apart.
No other CODATA constant is used. A new one is added here from the CODATA 2022 table, with
its relative standard uncertainty, before any module uses it.

The speed of sound is a modelling convention rather than a constant: 343 m/s is the value
for dry air near 20 °C that the spatial audio and cymatics models assume.

Numerical contract
------------------
Computation uses IEEE 754 binary64. NaN and infinity are refused where they enter, not
propagated: a request field that feeds a computation either bounds its value, which a
non-finite number fails, or sets ``allow_inf_nan=False``; engine entry points check
``math.isfinite``; and authentication documents, signed tokens and stored profiles are
parsed with hooks that refuse the JSON constants ``NaN`` and ``Infinity``. A comparison of
computed floating-point values states its tolerance where it is made; exact equality is
used only where an output is defined as a bit-exact reproduction, such as the parity of
the Rust and Python engines.
"""

from __future__ import annotations

from typing import Final

SPEED_OF_LIGHT_M_S: Final = 299_792_458.0
"""Speed of light in vacuum in metres per second (SI, exact; CODATA 2022)."""

STANDARD_GRAVITY_M_S2: Final = 9.806_65
"""Standard acceleration of gravity in metres per second squared (exact; CODATA 2022)."""

ASTRONOMICAL_UNIT_M: Final = 149_597_870_700.0
"""Astronomical unit in metres (exact; IAU 2012 Resolution B2)."""

SECONDS_PER_DAY: Final = 86_400.0
"""Seconds in one day of 86,400 SI seconds, as used for Julian days."""

ASTRONOMICAL_UNIT_KM: Final = ASTRONOMICAL_UNIT_M / 1_000.0
"""Astronomical unit in kilometres, derived from :data:`ASTRONOMICAL_UNIT_M`."""

LIGHT_AU_PER_DAY: Final = SPEED_OF_LIGHT_M_S * SECONDS_PER_DAY / ASTRONOMICAL_UNIT_M
"""Distance light travels in one day, in astronomical units, derived from the exact values."""

SPEED_OF_SOUND_AIR_M_S: Final = 343.0
"""Speed of sound in dry air near 20 °C in metres per second (modelling convention)."""
