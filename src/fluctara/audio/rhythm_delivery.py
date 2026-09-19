# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Rhythm delivery on an audible carrier
"""Deliver a slow rhythm on an audible carrier, by amplitude modulation or binaurally.

A rhythm is given by its phase ``φ(t)`` in radians, so a steady rhythm of ``f`` Hz is
``2π·f·t`` and a gliding rhythm is the closed-form integral of its instantaneous
frequency. The carrier ``c`` is a whole number of hertz between 100 Hz and 600 Hz.

``amplitude_modulation`` (mono)
    ``sin(2π·c·t) · ½(1 + sin φ(t))``. The rhythm is in the loudness envelope of the
    sound itself, so it is heard from loudspeakers as well as headphones.

``binaural`` (stereo)
    Left ``sin(2π·c·t)``, right ``sin(2π·c·t + φ(t))``. Each ear hears a steady tone;
    the right ear's instantaneous frequency is ``c + φ'(t)/2π``, so the rhythm is the
    frequency difference between the ears. It is not present in either channel and is
    formed only when each ear receives its own channel, which requires headphones. A
    difference below about 1 Hz is heard as a slow drift of the tone between the ears
    rather than as a beat.

Both deliveries start with the ears in phase and reach a peak of 1 before level
normalisation, so the same output peak can be requested for either.
"""

from __future__ import annotations

import math

import numpy as np
import numpy.typing as npt

from fluctara.audio.block_render import Signal

#: Deliveries a rhythm can be rendered with.
DELIVERIES = ("amplitude_modulation", "binaural")
#: Lowest admitted carrier in hertz.
CARRIER_MIN_HZ = 100
#: Highest admitted carrier in hertz.
CARRIER_MAX_HZ = 600
#: Carrier used when a request does not name one.
DEFAULT_CARRIER_HZ = 432


def delivery_channels(
    *, carrier_hz: float, delivery: str, highest_rhythm_hz: float, sample_rate: int
) -> int:
    """Validate a carrier and delivery and return the number of channels they render.

    Parameters
    ----------
    carrier_hz : float
        Carrier frequency, between :data:`CARRIER_MIN_HZ` and :data:`CARRIER_MAX_HZ`.
    delivery : str
        One of :data:`DELIVERIES`.
    highest_rhythm_hz : float
        Fastest instantaneous rhythm the caller will deliver; the upper sideband or the
        right-ear tone ``carrier_hz + highest_rhythm_hz`` must lie below Nyquist.
    sample_rate : int
        Render sample rate in hertz.

    Returns
    -------
    int
        1 for amplitude modulation, 2 for binaural delivery.

    Raises
    ------
    ValueError
        The delivery is unknown, the carrier is outside its range or the fastest
        component cannot be represented at ``sample_rate``.
    """
    if delivery not in DELIVERIES:
        raise ValueError(f"delivery must be one of {DELIVERIES}")
    if not (math.isfinite(carrier_hz) and CARRIER_MIN_HZ <= carrier_hz <= CARRIER_MAX_HZ):
        raise ValueError(f"carrier_hz must be between {CARRIER_MIN_HZ} Hz and {CARRIER_MAX_HZ} Hz")
    if carrier_hz + highest_rhythm_hz >= sample_rate / 2.0:
        raise ValueError("carrier_hz plus the rhythm must lie below the Nyquist frequency")
    return 2 if delivery == "binaural" else 1


def deliver(
    t: npt.NDArray[np.float64],
    *,
    carrier_hz: float,
    rhythm_phase: npt.NDArray[np.float64],
    delivery: str,
) -> Signal:
    """Return ``(channels, frames)`` samples carrying ``rhythm_phase`` on the carrier.

    ``t`` and ``rhythm_phase`` are sample times in seconds and the rhythm phase in
    radians at those times; ``delivery`` must already be validated by
    :func:`delivery_channels`.
    """
    carrier_phase = 2 * np.pi * carrier_hz * t
    if delivery == "binaural":
        return np.stack((np.sin(carrier_phase), np.sin(carrier_phase + rhythm_phase)))
    envelope = 0.5 * (1.0 + np.sin(rhythm_phase))
    result: Signal = (np.sin(carrier_phase) * envelope)[np.newaxis, :]
    return result


__all__ = [
    "CARRIER_MAX_HZ",
    "CARRIER_MIN_HZ",
    "DEFAULT_CARRIER_HZ",
    "DELIVERIES",
    "deliver",
    "delivery_channels",
]
