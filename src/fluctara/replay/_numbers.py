# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Numbers read from an analyser's mapping, checked rather than assumed
"""Read one number from the mapping an analyser returns, refusing anything else."""

from __future__ import annotations

from collections.abc import Mapping


def number_at(values: Mapping[str, object], key: str) -> float:
    """Return ``values[key]`` as a float, refusing a value that is not a real number.

    Analysers return mappings whose values are not all numbers (an EEG band
    mapping also carries the ``dominant`` band label), so a reading is checked
    before it is used. ``bool`` is refused although it is an ``int`` subclass.

    Parameters
    ----------
    values : Mapping[str, object]
        Mapping returned by an analyser.
    key : str
        Name of the reading.

    Returns
    -------
    float
        The reading.

    Raises
    ------
    ValueError
        If the reading is not an ``int`` or ``float``.

    Notes
    -----
    ``KeyError`` — If the analyser returned no such reading.
    """
    value = values[key]
    if isinstance(value, bool) or not isinstance(value, int | float):
        raise ValueError(f"analyser reading {key!r} is not a number: {value!r}")
    return float(value)
