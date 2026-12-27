# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — BrainFlow descriptor rows and frame channels
"""Check native preset declarations against stream and replay channel positions."""

from __future__ import annotations

import pytest
from brainflow.board_shim import BoardIds, BoardShim

from fluctara.devices.catalog import DEVICE_CATALOG
from fluctara.devices.frames import SignalFrameFactory, signal_frame_channels
from fluctara.devices.neuro.brainflow_adapter import (
    NOT_REPORTED,
    PINNED_HARDWARE_IDS,
    BrainFlowPresetLayout,
    not_reported_quality,
    parse_brainflow_descriptor,
)
from fluctara.devices.neuro.brainflow_inventory import recording_inventory


def _check_channel_order(layout: BrainFlowPresetLayout, board: int) -> None:
    """Give each physical row its own sample value and verify the simulated frame."""
    assert len(layout.row_indices) == len(set(layout.row_indices))
    excluded = [row for group in layout.refused for row in group.rows]
    assert len(excluded) == len(set(excluded))
    assert set(excluded).isdisjoint(layout.row_indices)
    assert layout.timestamp_channel not in layout.row_indices
    assert len(layout.not_reported) in (0, len(layout.channels))
    factory = SignalFrameFactory(
        stream_id=f"rows:{board}:{layout.preset}",
        source_id=f"board:{board}",
        source_kind="brainflow.playback",
        channels=layout.channels,
        sample_rate_hz=layout.sample_rate_hz,
        epoch_id="descriptor-check",
        simulated=True,
    )
    frame = factory.build([[row] for row in layout.row_indices], ticks=1, sequence=1)
    assert frame.source.simulated
    names = []
    for channel, values, row in zip(
        frame.channels, signal_frame_channels(frame), layout.row_indices, strict=True
    ):
        modality, _, position = channel.channel_id.partition(".channel.")
        assert values == [row] and position == str(row)
        names.append(modality)
    assert layout.modalities == tuple(dict.fromkeys(names))


def test_available_recording_presets_match_the_native_descriptors() -> None:
    """Every available file preset retains its channel order and every refusal stands."""
    inventory = recording_inventory(DEVICE_CATALOG)
    assert {entry["board_id"] for entry in inventory} == PINNED_HARDWARE_IDS
    for entry in inventory:
        board = entry["board_id"]
        presets = {int(value) for value in BoardShim.get_board_presets(board)}
        assert set(entry["presets"]) <= presets
        for preset in presets:
            descriptor = BoardShim.get_board_descr(board, preset)
            layout = parse_brainflow_descriptor(preset, descriptor, board_id=board)
            if preset not in entry["presets"]:
                assert layout is None, (board, preset)
                continue
            assert layout is not None, (board, preset)
            assert layout.sample_rate_hz == descriptor["sampling_rate"]
            assert layout.timestamp_channel == descriptor.get("timestamp_channel")
            _check_channel_order(layout, board)


def test_brainbit_placeholder_warnings_follow_the_marker() -> None:
    """The marker precedes the impedance and battery channels despite its higher row index."""
    board = BoardIds.BRAINBIT_BOARD.value
    layout = parse_brainflow_descriptor(0, BoardShim.get_board_descr(board), board_id=board)
    assert layout is not None
    assert layout.row_indices == (1, 2, 3, 4, 11, 5, 6, 7, 8, 9)
    assert layout.not_reported == (None,) * 5 + (0.0,) * 4 + (-1.0,)
    samples = [[0.0] for _ in layout.row_indices]
    notes = not_reported_quality(layout, samples)
    assert [(n.channel_index, n.code) for n in notes] == [(i, NOT_REPORTED) for i in (5, 6, 7, 8)]
    samples[-1] = [-1.0]
    assert [n.channel_index for n in not_reported_quality(layout, samples)] == [5, 6, 7, 8, 9]


def test_montage_changes_only_selected_electrodes() -> None:
    """Relabelling two shared inputs cannot move a later impedance channel or its warning."""
    board = BoardIds.GANGLION_BOARD.value
    descriptor = BoardShim.get_board_descr(board)
    base = parse_brainflow_descriptor(0, descriptor, board_id=board)
    selected = parse_brainflow_descriptor(
        0, descriptor, board_id=board, exg_montage={1: "emg", 3: "emg"}
    )
    assert base is not None and selected is not None
    assert selected.modalities == ("emg", "eeg", "accel", "marker", "impedance")
    assert selected.row_indices == base.row_indices
    assert selected.not_reported == base.not_reported
    assert selected.refused == base.refused
    for row, before, after in zip(
        selected.row_indices, base.channels, selected.channels, strict=True
    ):
        if row in (1, 3):
            assert after.channel_id == f"emg.channel.{row}"
            assert after.unit_ucum == before.unit_ucum == "uV"
        else:
            assert after == before
    _check_channel_order(selected, board)


def test_montage_cannot_admit_a_row_without_a_unit() -> None:
    """Validate the requested assignment even when the preset has no usable channels."""
    synthetic = BoardShim.get_board_descr(BoardIds.SYNTHETIC_BOARD.value)
    row = synthetic["resistance_channels"][0]
    descriptor = {"sampling_rate": synthetic["sampling_rate"], "resistance_channels": [row]}
    assert parse_brainflow_descriptor(0, descriptor) is None
    with pytest.raises(ValueError, match=f"row {row} does not support"):
        parse_brainflow_descriptor(0, descriptor, exg_montage={row: "ecg"})
