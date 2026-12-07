# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Native sample reader: byte order and strides give the same values
"""Byte-swapped and reversed float arrays reach the engine with their true values.

The engine copies a float64 or float32 buffer in its host's byte order straight through a
memory view. A buffer in the other byte order must not be copied that way: its bytes would
arrive unswapped. These tests compare each array form with the plain list of the same values,
for a float64 binding and a float32 binding.
"""

from __future__ import annotations

import math

import fluctara_engine
import numpy as np
import pytest

SAMPLES = 4_096


def _series() -> list[float]:
    """Return a deterministic tone whose float32 rounding is exact in float64."""
    return [
        float(np.float32(math.sin(2 * math.pi * 0.01 * index) + 0.25 * math.sin(index / 7)))
        for index in range(SAMPLES)
    ]


@pytest.mark.parametrize("dtype", ["<f8", ">f8", "<f4", ">f4"])
def test_cross_correlation_reads_each_byte_order_as_the_list(dtype: str) -> None:
    """A float64 binding gives the list's result for either byte order of either width."""
    values = _series()
    expected = fluctara_engine.py_cross_correlate(values, values, 8)
    array = np.asarray(values, dtype=dtype)
    assert fluctara_engine.py_cross_correlate(array, array, 8) == expected


@pytest.mark.parametrize("dtype", ["<f8", ">f8", "<f4", ">f4"])
def test_a_reversed_view_reads_as_the_reversed_list(dtype: str) -> None:
    """A negative-stride view gives the result of its values in view order."""
    values = _series()
    expected = fluctara_engine.py_cross_correlate(values[::-1], values[::-1], 8)
    view = np.asarray(values, dtype=dtype)[::-1]
    assert fluctara_engine.py_cross_correlate(view, view, 8) == expected


@pytest.mark.parametrize("dtype", ["<f4", ">f4", "<f8", ">f8"])
def test_a_float32_binding_reads_each_byte_order_as_the_list(dtype: str) -> None:
    """A float32 binding returns the list's samples for either byte order of either width."""
    values = _series()
    expected = fluctara_engine.RustSymmetricDcBlocker(48_000, 10.0).process_stereo(values, values)
    channel = np.asarray(values, dtype=dtype)
    actual = fluctara_engine.RustSymmetricDcBlocker(48_000, 10.0).process_stereo(channel, channel)
    assert actual == expected
