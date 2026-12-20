# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — The stateless draw every ambient generator makes its choices with
"""One reproducible number from a seed, an index and a lane.

Every choice an ambient source makes — which fragment of a recording plays, from
where, how loud — has to be answerable without knowing what was decided before
it. That is what keeps a render seekable: frame two billion costs the same as
frame zero, a span splits into blocks that join with no seam, and `pcm_sha256`
stays a function of the request rather than of how a producer happened to cut it.

The draw is the SplitMix64 finaliser applied to `seed + index·φ + lane·ψ`, with
the two odd multipliers taken from that construction. It is the same arithmetic
the Rust generator already uses for procedural ambience, kept identical here on
purpose: the two implementations must agree bit for bit or a Python-side render
and a Rust-side render of the same source stop being the same audio.

*Lane* separates independent questions asked at the same index. Drawing a clip
and an offset for the same grain uses one index and two lanes, so the two answers
are uncorrelated; reusing a lane would tie them together and the material would
visibly repeat.

Two implementations live here. The scalar one is written in Python integers and
is the readable statement of the algorithm; the series one is written in numpy
and is what a render actually calls, because a block of grains asks the question
thousands of times. They are held to exact agreement by test rather than by
inspection.
"""

from __future__ import annotations

from typing import Final

import numpy as np
import numpy.typing as npt

#: Odd multiplier applied to the index, from the SplitMix64 construction.
INDEX_MULTIPLIER: Final = 0x9E3779B97F4A7C15

#: Odd multiplier applied to the lane, from the same construction.
LANE_MULTIPLIER: Final = 0xD1B54A32D192ED03

#: First finalising multiplier.
FIRST_MIX_MULTIPLIER: Final = 0xBF58476D1CE4E5B9

#: Second finalising multiplier.
SECOND_MIX_MULTIPLIER: Final = 0x94D049BB133111EB

#: Mantissa width the draw is quantised to, matching a double's 53 bits.
MANTISSA_BITS: Final = 53

_MASK: Final = 0xFFFFFFFFFFFFFFFF
_SCALE: Final = float(1 << MANTISSA_BITS)


def hash_unit(seed: int, index: int, lane: int) -> float:
    """Draw one number in [0, 1) for a seed, an index and a lane.

    Parameters
    ----------
    seed : int
        Source seed. Interpreted as an unsigned 64-bit value.
    index : int
        What is being decided about — a grain number, a frame, a lattice point.
    lane : int
        Which question is being asked at that index.

    Returns
    -------
    float
        A value in [0, 1), uniform to the extent SplitMix64 is, and identical to
        what the Rust generator draws for the same three arguments.
    """
    value = (seed + index * INDEX_MULTIPLIER + lane * LANE_MULTIPLIER) & _MASK
    value ^= value >> 30
    value = (value * FIRST_MIX_MULTIPLIER) & _MASK
    value ^= value >> 27
    value = (value * SECOND_MIX_MULTIPLIER) & _MASK
    value ^= value >> 31
    return (value >> (64 - MANTISSA_BITS)) / _SCALE


def hash_unit_series(
    seed: int, indices: npt.NDArray[np.uint64], lane: int
) -> npt.NDArray[np.float64]:
    """Draw one number in [0, 1) for each of many indices at one lane.

    Parameters
    ----------
    seed : int
        Source seed. Interpreted as an unsigned 64-bit value.
    indices : npt.NDArray[np.uint64]
        The indices being decided about, as unsigned 64-bit values.
    lane : int
        Which question is being asked at each index.

    Returns
    -------
    npt.NDArray[np.float64]
        One float64 in [0, 1) per index, equal element by element to what
        `hash_unit` returns for the same arguments.
    """
    offset = np.uint64((seed + lane * LANE_MULTIPLIER) & _MASK)
    value = indices * np.uint64(INDEX_MULTIPLIER) + offset
    value ^= value >> np.uint64(30)
    value *= np.uint64(FIRST_MIX_MULTIPLIER)
    value ^= value >> np.uint64(27)
    value *= np.uint64(SECOND_MIX_MULTIPLIER)
    value ^= value >> np.uint64(31)
    return (value >> np.uint64(64 - MANTISSA_BITS)).astype(np.float64) / _SCALE
