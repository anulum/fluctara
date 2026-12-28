# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — IEEE-11073 decimal words for Bluetooth sensor profiles
"""Decode the signed decimal fields of Bluetooth FLOAT and SFLOAT words."""

from __future__ import annotations

from numbers import Integral

# At exponent zero the five consecutive codes straddle the mantissa sign bit.
_SPECIAL_VALUES = ("+INFINITY", "NaN", "NRes", "RFU", "-INFINITY")


class ReservedWord(ValueError):
    """The wire word names a special value instead of a measurement."""


def _integer(raw: object) -> int:
    """Widen integer scalars before sign extension without accepting a boolean or a float."""
    if isinstance(raw, bool) or not isinstance(raw, Integral):
        raise ValueError("expected an integer sensor word")
    return int(raw)


def decode_sfloat(raw: int) -> float:
    """Decode a signed 12-bit mantissa and signed 4-bit decimal exponent."""
    word = raw if type(raw) is int else _integer(raw)
    if not 0 <= word <= 0xFFFF:
        raise ValueError("expected an unsigned 16-bit sensor word")
    if 0x07FE <= word <= 0x0802:
        raise ReservedWord(_SPECIAL_VALUES[word - 0x07FE])
    mantissa = word & 0x0FFF
    if mantissa >= 0x0800:
        mantissa -= 0x1000
    exponent = word >> 12
    if exponent >= 0x08:
        exponent -= 0x10
    return float(mantissa) * (10.0**exponent)


def decode_float(raw: int) -> float:
    """Decode a signed 24-bit mantissa and signed 8-bit decimal exponent."""
    word = raw if type(raw) is int else _integer(raw)
    if not 0 <= word <= 0xFFFFFFFF:
        raise ValueError("expected an unsigned 32-bit sensor word")
    if 0x007FFFFE <= word <= 0x00800002:
        raise ReservedWord(_SPECIAL_VALUES[word - 0x007FFFFE])
    mantissa = word & 0x00FFFFFF
    if mantissa >= 0x00800000:
        mantissa -= 0x01000000
    exponent = word >> 24
    if exponent >= 0x80:
        exponent -= 0x100
    # Even the largest magnitude is at most 2**23 * 10**127 in binary64.
    return float(mantissa) * (10.0**exponent)
