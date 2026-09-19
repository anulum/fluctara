# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Scheduled waveform tests
"""Block rendering primitives: placed waveforms (mono and stereo) and linear running sums."""

from __future__ import annotations

import numpy as np
import pytest

from fluctara.audio.block_render import ScheduledWaveforms, linear_running_sum

_CUTS = ((0, 3), (3, 9), (9, 17), (17, 20))


def test_mono_waveforms_added_in_blocks_equal_waveforms_added_at_once() -> None:
    """A waveform that straddles block boundaries is split without loss or overlap."""
    schedule = ScheduledWaveforms(
        np.arange(1.0, 13.0).reshape(2, 6),
        np.array([0, 5, 16], dtype=np.int64),
        np.array([0, 1, 0], dtype=np.int64),
    )
    whole = np.zeros(20)
    schedule.add_to(whole, 0, 20)
    split = np.zeros(20)
    for start, stop in _CUTS:
        block = np.zeros(stop - start)
        schedule.add_to(block, start, stop)
        split[start:stop] = block
    assert np.array_equal(split, whole)
    assert whole[5] == 6.0 + 7.0
    assert whole[16:].tolist() == [1.0, 2.0, 3.0, 4.0]


def test_stereo_waveforms_are_added_to_each_channel() -> None:
    """Per-channel waveforms land in their channels across block boundaries."""
    cue = np.stack((np.arange(1.0, 5.0), -np.arange(1.0, 5.0)))[np.newaxis, :, :]
    schedule = ScheduledWaveforms(cue, np.array([2, 8], dtype=np.int64), np.zeros(2, np.int64))
    split = np.zeros((2, 20))
    for start, stop in _CUTS:
        block = np.zeros((2, stop - start))
        schedule.add_to(block, start, stop)
        split[:, start:stop] = block
    assert split[0, 2:6].tolist() == split[0, 8:12].tolist() == [1.0, 2.0, 3.0, 4.0]
    assert np.array_equal(split[1], -split[0])
    assert np.count_nonzero(split[0]) == 8


def test_an_empty_schedule_leaves_the_block_unchanged() -> None:
    """No starts means nothing is added."""
    schedule = ScheduledWaveforms(np.ones((1, 4)), np.zeros(0, np.int64), np.zeros(0, np.int64))
    block = np.zeros(10)
    schedule.add_to(block, 0, 10)
    assert not block.any()


@pytest.mark.parametrize("count", [1, 2, 7, 1_000])
def test_linear_running_sum_is_the_running_sum_of_linspace(count: int) -> None:
    """The closed form equals ``cumsum(linspace)`` at every index."""
    index = np.arange(count, dtype=np.int64)
    expected = np.cumsum(np.linspace(200.0, 150.0, count))
    assert np.allclose(linear_running_sum(index, 200.0, 150.0, count), expected, rtol=1e-13)
