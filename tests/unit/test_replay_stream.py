# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Test Signal Replay
"""Unit tests for window framing and the device-substitute replay stream."""

from __future__ import annotations

from pathlib import Path

import numpy as np
import pytest

from fluctara.devices.frames import signal_frame_channels
from fluctara.replay.edf import EdfReader
from fluctara.replay.stream import SignalReplay, window_starts
from tests.unit._edf_fixture import write_edf


def test_window_starts_overlapping() -> None:
    assert list(window_starts(10, 4, 2)) == [0, 2, 4, 6]


def test_window_starts_exact_fit() -> None:
    assert list(window_starts(8, 4, 4)) == [0, 4]


def test_window_starts_shorter_than_window_is_empty() -> None:
    assert list(window_starts(3, 4, 1)) == []


def test_window_starts_hop_larger_than_window() -> None:
    assert list(window_starts(12, 4, 6)) == [0, 6]


@pytest.mark.parametrize("window_size", [0, -1])
def test_window_starts_bad_window_size(window_size: int) -> None:
    with pytest.raises(ValueError, match="window_size must be positive"):
        window_starts(10, window_size, 1)


@pytest.mark.parametrize("hop", [0, -3])
def test_window_starts_bad_hop(hop: int) -> None:
    with pytest.raises(ValueError, match="hop must be positive"):
        window_starts(10, 4, hop)


def test_from_array_non_overlapping() -> None:
    replay = SignalReplay.from_array(np.arange(10.0), sample_rate=4.0, window_size=4)
    assert replay.window_count() == 2
    windows = list(replay.windows())
    assert np.array_equal(windows[0], [0, 1, 2, 3])
    assert np.array_equal(windows[1], [4, 5, 6, 7])  # trailing [8, 9] dropped


def test_from_array_overlapping_hop() -> None:
    replay = SignalReplay.from_array(np.arange(8.0), sample_rate=4.0, window_size=4, hop=2)
    windows = list(replay.windows())
    assert [w.tolist() for w in windows] == [[0, 1, 2, 3], [2, 3, 4, 5], [4, 5, 6, 7]]


def test_replay_properties() -> None:
    replay = SignalReplay.from_array(np.zeros(16), sample_rate=128.0, window_size=8)
    assert replay.sample_rate == 128.0
    assert replay.window_size == 8


def test_frames_are_canonical_deterministic_replay() -> None:
    replay = SignalReplay.from_array(
        np.arange(8.0),
        sample_rate=4.0,
        window_size=4,
    )
    frames = list(replay.frames())
    assert [frame.time.sequence for frame in frames] == [1, 2]
    assert [frame.time.ticks for frame in frames] == [0, 1_000_000_000]
    assert all(frame.source.simulated for frame in frames)
    assert signal_frame_channels(frames[1]) == [[4.0, 5.0, 6.0, 7.0]]


def test_from_edf_matches_direct_read(tmp_path: Path) -> None:
    channel = np.linspace(-60.0, 60.0, 512)
    path = write_edf(tmp_path / "s.edf", [channel], [256], 2)
    with EdfReader(path) as reader:
        replay = SignalReplay.from_edf(reader, 0, window_size=128)
        assert replay.sample_rate == 256.0
        assert replay.window_count() == 4
        windows = list(replay.windows())
        assert np.allclose(windows[0], reader.read_physical(0, 0, 128))
        assert np.allclose(windows[3], reader.read_physical(0, 384, 128))
        frames = list(replay.frames())
        assert frames[0].channels[0].channel_id
        assert frames[0].samples.encoding == "float64"
