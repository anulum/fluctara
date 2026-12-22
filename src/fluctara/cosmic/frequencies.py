# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Documented cosmic frequency references
"""Frequency references that name where each number comes from.

Every entry is either a measured resonance or one divided out of a documented period, and
carries the period it was derived from and the source that documents it. A number nobody can
source does not belong here: the earlier table mixed real pulsar rotation rates with values
such as a "Sirius orbit" of 1e-4 Hz — five orders of magnitude away from the 50.1-year binary
period — and an "Andromeda radial" figure that was a velocity, not a frequency at all.

These are physical timing references. Playing a tone at a derived frequency is entrainment
practice, not an effect of the body it was derived from; no biological claim is made here.
"""

from __future__ import annotations

from dataclasses import dataclass

from fluctara.cosmic.catalogue import PULSAR_TIMINGS
from fluctara.protocols.schumann import SCHUMANN_SOURCE
from fluctara.protocols.schumann import mode as schumann_mode

#: Seconds in a Julian year, the unit the period sources use.
_JULIAN_YEAR_S = 365.25 * 86_400.0


@dataclass(frozen=True)
class FrequencyReference:
    """One frequency and the record it came from.

    Attributes
    ----------
    key : str
        Stable identifier used by the routes.
    display_name : str
        Human-readable name of the phenomenon.
    frequency_hz : float
        The frequency itself, measured or derived from ``period_seconds``.
    basis : str
        How the number was obtained, in plain words.
    source : str
        The record that documents the measurement or the period.
    period_seconds : float | None
        The period the frequency was divided out of, when it was derived from one.
    """

    key: str
    display_name: str
    frequency_hz: float
    basis: str
    source: str
    period_seconds: float | None = None


def _from_period(
    key: str, display_name: str, period_seconds: float, source: str
) -> FrequencyReference:
    """Build a reference whose frequency is one divided by a documented period."""
    return FrequencyReference(
        key=key,
        display_name=display_name,
        frequency_hz=1.0 / period_seconds,
        basis="one divided by the documented period",
        period_seconds=period_seconds,
        source=source,
    )


def _pulsar_reference(key: str, catalogue_key: str) -> FrequencyReference:
    """Build a reference from a pulsar's catalogued rotation timing."""
    timing = PULSAR_TIMINGS[catalogue_key]
    return FrequencyReference(
        key=key,
        display_name=timing.name,
        frequency_hz=timing.frequency_hz,
        basis="catalogued pulsar rotation rate",
        period_seconds=timing.period_ms / 1_000.0,
        source="fluctara.cosmic.catalogue PULSAR_TIMINGS (ATNF pulsar catalogue values)",
    )


def _schumann_reference(order: int, display_name: str) -> FrequencyReference:
    """Build a reference for one Schumann mode from the module that holds them all."""
    entry = schumann_mode(order)
    # Invariant: this module asks for modes one to three, and all three are published.
    if entry is None:  # pragma: no cover - the table holds every mode asked for here
        raise LookupError(f"Missing published Schumann mode {order}")
    low, high = entry.published_range_hz
    return FrequencyReference(
        key="schumann" if order == 1 else f"schumann_mode_{order}",
        display_name=display_name,
        frequency_hz=entry.frequency_hz,
        basis=f"measured cavity resonance; published peaks fall between {low} and {high} Hz",
        source=SCHUMANN_SOURCE,
    )


REFERENCES: tuple[FrequencyReference, ...] = (
    _schumann_reference(1, "Schumann resonance, first mode"),
    _schumann_reference(2, "Schumann resonance, second mode"),
    _schumann_reference(3, "Schumann resonance, third mode"),
    _from_period(
        "earth_orbit",
        "Earth's orbital period",
        _JULIAN_YEAR_S,
        "One Julian year, 365.25 days (IAU definition)",
    ),
    _from_period(
        "moon_orbit",
        "Moon's sidereal orbital period",
        27.321_661 * 86_400.0,
        "Sidereal month, 27.321661 days (IAU/IMCCE)",
    ),
    _from_period(
        "sirius_binary",
        "Sirius A/B binary orbital period",
        50.1284 * _JULIAN_YEAR_S,
        "Sirius binary orbital period, 50.1284 years (Bond et al. 2017, ApJ 840:70)",
    ),
    _from_period(
        "galactic_year",
        "Sun's galactic orbital period",
        225e6 * _JULIAN_YEAR_S,
        "Galactic year, about 225 million years (Sun's orbit about the Galactic centre)",
    ),
    _pulsar_reference("crab_pulsar", "crab_pulsar"),
    _pulsar_reference("vela_pulsar", "vela_pulsar"),
    _pulsar_reference("millisecond_psr", "millisecond_pulsar"),
)

#: References by key, for lookup from the routes.
BY_KEY: dict[str, FrequencyReference] = {ref.key: ref for ref in REFERENCES}


def reference(key: str) -> FrequencyReference | None:
    """Return the reference stored under ``key``, case-insensitively, or ``None``."""
    return BY_KEY.get(key.lower())


def frequency_map() -> dict[str, float]:
    """Return ``key → frequency in hertz`` for every documented reference."""
    return {ref.key: ref.frequency_hz for ref in REFERENCES}
