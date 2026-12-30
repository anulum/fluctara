# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Sample clocks in BrainFlow recordings
"""Exercise time validation across real board layouts and a sealed bench capture."""

from __future__ import annotations

import hashlib
import math
import time
from dataclasses import replace

import numpy as np
import pytest
from brainflow.board_shim import BoardIds, BoardShim
from numpy.typing import NDArray

from fluctara.contracts.device_bench import (
    BenchTarget,
    CaptureAuthority,
    EvidenceTier,
    LifecycleKind,
    PayloadEncoding,
)
from fluctara.contracts.frames import SignalFrame
from fluctara.devices.bench.capture import CaptureRecorder, brainflow_chunk_sink
from fluctara.devices.bench.replay import replay_brainflow_capture
from fluctara.devices.catalog import DEVICE_CATALOG, DeviceType
from fluctara.devices.frames import signal_frame_to_device_data
from fluctara.devices.neuro.brainflow_adapter import BrainFlowAdapter

_EXPLORE = DEVICE_CATALOG[DeviceType.MENTALAB_EXPLORE_4]


def _block(preset: int, *times: float) -> NDArray[np.float64]:
    """Give Explore electrodes or motion axes and their clock distinct values."""
    descriptor = BoardShim.get_board_descr(_EXPLORE.board_id, preset)
    block = np.zeros((descriptor["num_rows"], len(times)), dtype=np.float64)
    block[1] = np.arange(len(times)) - 1.5
    block[descriptor["timestamp_channel"]] = times
    return block


@pytest.mark.parametrize("bad", [math.nan, math.inf, -1.0, 1e300])
def test_invalid_sample_time_preserves_signal_and_previous_anchor(bad: float) -> None:
    """An invalid time anywhere in a block leaves the previous clock reading intact."""
    adapter = BrainFlowAdapter(_EXPLORE)
    eeg, _, _ = adapter.replay_streams()
    first = adapter.build_frame(eeg, _block(0, 4.0), 10_000_000)
    assert first.clock_drift_ns == 0
    for index, times in enumerate(((5.0, bad, 6.0), (bad,), (5.0, 7.0, bad)), start=2):
        frame = adapter.build_frame(eeg, _block(0, *times), index * 10_000_000)
        assert [issue.code for issue in frame.quality] == ["source_timestamp_invalid"]
        assert frame.time.sequence == index
        assert frame.samples.values[: len(times)] == [-1.5, -0.5, 0.5][: len(times)]
        projected = signal_frame_to_device_data(frame)
        assert "source_timestamp_ns" not in projected
        assert "clock_drift_ns" not in projected
    recovered = adapter.build_frame(eeg, _block(0, 4.1, 4.2), 50_000_000)
    assert recovered.quality == []
    assert recovered.clock_drift_ns == 160_000_000


def test_eeg_only_replay_does_not_invent_a_source_clock() -> None:
    """A generic playback board has only the EEG rows specified by its caller."""
    info = replace(_EXPLORE, board_id=BoardIds.PLAYBACK_FILE_BOARD.value)
    adapter = BrainFlowAdapter(info)
    (eeg,) = adapter.replay_streams()
    frames: list[SignalFrame] = []
    rows = _block(0, 5.0, 6.0)[: max(info.eeg_channels) + 1]
    adapter.deliver_block(eeg, rows, frames.append)
    (frame,) = frames
    assert frame.samples.values[:2] == [-1.5, -0.5]
    assert frame.source_timestamp_ns is None
    assert frame.clock_drift_ns is None
    assert "source_timestamp_ns" not in signal_frame_to_device_data(frame)


def test_incomplete_explore_block_does_not_reset_the_previous_anchor() -> None:
    """Losing both the clock and the marker must not mask a backwards step."""
    adapter = BrainFlowAdapter(_EXPLORE)
    eeg, _, _ = adapter.replay_streams()
    row = BoardShim.get_board_descr(_EXPLORE.board_id, 0)["timestamp_channel"]
    frames: list[SignalFrame] = []
    adapter.deliver_block(eeg, _block(0, 4.0), frames.append)
    adapter.deliver_block(eeg, _block(0, 5.0, 6.0)[:row], frames.append)
    adapter.deliver_block(eeg, _block(0, 3.5, 5.0), frames.append)

    first, final = frames
    assert adapter.samples_received == 3
    assert adapter.short_frame_drops == 1
    assert final.time.sequence == 2
    assert final.clock_drift_ns == 1_000_000_000 - (final.time.ticks - first.time.ticks)
    assert [q.code for q in final.quality] == ["source_timestamp_non_monotonic"]


def test_preset_clocks_are_independent_across_block_boundaries() -> None:
    """Check a join even when the final reading catches up and another preset intervenes."""
    adapter = BrainFlowAdapter(_EXPLORE)
    eeg, motion, _ = adapter.replay_streams()
    frames: list[SignalFrame] = []
    adapter.deliver_block(eeg, _block(0, 99.0, 100.0), frames.append)
    adapter.deliver_block(motion, _block(1, 1.0, 1.0), frames.append)
    adapter.deliver_block(eeg, _block(0, 99.5, 101.0), frames.append)
    adapter.deliver_block(motion, _block(1, 1.0, 2.0), frames.append)
    assert [f.source_timestamp_ns for f in frames] == [
        100_000_000_000,
        1_000_000_000,
        101_000_000_000,
        2_000_000_000,
    ]
    assert [[q.code for q in f.quality] for f in frames] == [
        [],
        [],
        ["source_timestamp_non_monotonic"],
        [],
    ]
    assert adapter.samples_received == 8


def test_capture_replays_an_internal_clock_reversal_without_losing_samples() -> None:
    """Record a backwards step hidden by increasing endpoints and replay the evidence."""
    adapter = BrainFlowAdapter(_EXPLORE)
    eeg, _, _ = adapter.replay_streams()
    recorder = CaptureRecorder(payload_encoding=PayloadEncoding.BRAINFLOW_ROWS_F64LE, start_ns=0)
    recorder.add_lifecycle(LifecycleKind.CONNECTED, arrival_ns=0)
    frames: list[SignalFrame] = []
    adapter.deliver_block(
        eeg,
        _block(0, 10.0, 10.02, 10.01, 10.03),
        frames.append,
        on_chunk=brainflow_chunk_sink(recorder, counter_row=0),
    )
    (frame,) = frames
    assert [issue.code for issue in frame.quality] == ["source_timestamp_non_monotonic"]
    assert frame.clock_drift_ns == 0
    assert frame.source_timestamp_ns == 10_030_000_000
    recorder.add_frame(frame)
    recorder.add_lifecycle(LifecycleKind.DISCONNECTED, arrival_ns=time.monotonic_ns())
    capture = recorder.seal(
        capture_id="explore.clock",
        target=BenchTarget(
            device_type=_EXPLORE.device_type.value,
            transport="brainflow_local",
            adapter_id="fluctara.brainflow",
            adapter_version="test",
            unit_serial_sha256="sha256:" + hashlib.sha256(b"explore-clock").hexdigest(),
            firmware_version="synthetic",
            host_os="linux",
            host_os_version="test",
            runtime_id="brainflow",
            runtime_version="5.24.0",
            application_version="test",
            site_id="bench.integration-test",
        ),
        tier=EvidenceTier.SIGNAL_PATH,
        authority=CaptureAuthority.SYNTHETIC_FIXTURE,
        procedure_id="bench.explore.clock",
        procedure_version=1,
        started_at_utc_us=1_796_334_000_000_000,
    )
    replay = replay_brainflow_capture(capture, _EXPLORE)
    assert replay.matches
    (rebuilt,) = replay.frames
    assert rebuilt.quality == frame.quality
    assert rebuilt.samples.values == frame.samples.values
    assert rebuilt.samples.values[:4] == [-1.5, -0.5, 0.5, 1.5]
