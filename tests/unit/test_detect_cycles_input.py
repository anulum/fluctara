# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — The cycle detector reads every supported sample container identically
"""``py_detect_cycles`` gives the same cycles whatever container carries its samples.

The binding reads a list item by item, copies a one-dimensional float64 or float32 buffer
(a NumPy array or an ``array``) through memory-view slices, and reads any other sequence
through its iterator, handing the interpreter over between steps. Each path must see
exactly the same numbers.
"""

from __future__ import annotations

import math
from array import array
from collections.abc import Callable, Sequence

import fluctara_engine
import numpy as np
import numpy.typing as npt
import pytest

SAMPLES = 200_000
"""Enough samples to span several conversion chunks."""


def _series(samples: int = SAMPLES) -> list[float]:
    """Return a unit-rate series with cycles at 0.05 and 0.31 per sample."""
    return [
        math.sin(2 * math.pi * 0.05 * index) + 0.1 * math.sin(2 * math.pi * 0.31 * index)
        for index in range(samples)
    ]


def _cycles(
    data: Sequence[float] | npt.NDArray[np.float64] | npt.NDArray[np.float32],
) -> object:
    """Return the detected cycles of ``data`` at one sample per second."""
    return fluctara_engine.py_detect_cycles(data, 1.0, 0.001, 0.5)


def test_every_container_of_the_same_samples_gives_the_same_cycles() -> None:
    """A list, a tuple, a float64 array and a float64 NumPy array agree exactly."""
    series = _series()
    reference = _cycles(series)
    assert reference
    assert _cycles(tuple(series)) == reference
    assert _cycles(array("d", series)) == reference
    assert _cycles(np.asarray(series, dtype=np.float64)) == reference


def test_containers_read_element_by_element_give_their_own_values() -> None:
    """A strided or float32 array and a list of ints give the cycles of their own values."""
    series = _series()
    strided = np.asarray(series, dtype=np.float64)[::2]
    assert _cycles(strided) == _cycles([float(value) for value in strided])
    narrow = np.asarray(series, dtype=np.float32)
    assert _cycles(narrow) == _cycles([float(value) for value in narrow])
    whole = [int(1000 * value) for value in series]
    assert _cycles(whole) == _cycles([float(value) for value in whole])


def test_lists_of_every_chunk_shape_are_read_whole() -> None:
    """Short lists, lists of whole chunks and empty lists match the same tuples."""
    for samples in (1_000, 65_536, 131_072):
        series = _series(samples)
        assert _cycles(series) == _cycles(tuple(series))
    assert _cycles([]) == _cycles(())


@pytest.mark.parametrize(
    "data",
    [[0.0, "1.0", 2.0], (0.0, "1.0", 2.0), "0123", None, {0: 1.0}],
    ids=["list-str", "tuple-str", "str", "none", "dict"],
)
def test_samples_that_are_not_numbers_are_refused(data: object) -> None:
    """A non-numeric sample, a string, ``None`` or a mapping raises ``TypeError``."""
    # These inputs break the typed signature on purpose, so the binding is called untyped.
    detect_untyped: Callable[..., object] = fluctara_engine.py_detect_cycles
    with pytest.raises(TypeError):
        detect_untyped(data, 1.0, 0.001, 0.5)
