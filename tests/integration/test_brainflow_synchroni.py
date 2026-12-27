# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Round trips for Synchroni recordings
"""Check file identity, sample routing and timing disclosures on the native playback board."""

from __future__ import annotations

import time
from pathlib import Path

import numpy as np
import pytest
from brainflow.board_shim import BoardShim
from brainflow.data_filter import DataFilter

from fluctara.contracts.frames import QualitySeverity, SignalFrame
from fluctara.devices.catalog import DEVICE_CATALOG, DeviceType, IntegrationStatus
from fluctara.devices.errors import DeviceNotIntegratedError
from fluctara.devices.frames import signal_frame_channels
from fluctara.devices.neuro.brainflow_adapter import (
    BrainFlowAdapter,
    BrainFlowPlayback,
    describe_brainflow_presets,
    parse_brainflow_descriptor,
)


@pytest.mark.parametrize(
    ("device", "board", "eeg", "ecg", "rate"),
    [
        (DeviceType.SYNCHRONI_TRIO, 58, 2, True, 250),
        (DeviceType.SYNCHRONI_OCTO, 59, 7, True, 250),
        (DeviceType.OB5000MAX, 60, 8, False, 250),
        (DeviceType.SYNCHRONI_NEO, 61, 8, False, 250),
        (DeviceType.SYNCHRONI_UNO, 62, 1, False, 250),
        (DeviceType.OB3000, 63, 23, True, 500),
    ],
)
def test_file_preserves_row_identity_without_a_live_path(
    device: DeviceType, board: int, eeg: int, ecg: bool, rate: int, tmp_path: Path
) -> None:
    """Distinct signed voltages expose swapped rows, accidental scaling and ECG relabelling."""
    info = DEVICE_CATALOG[device]
    assert info.board_id == board and info.sample_rate == rate
    assert info.eeg_channels == tuple(range(1, eeg + 1))
    assert info.integration is IntegrationStatus.NOT_INTEGRATED
    assert info.brainflow_replayable and not info.server_connectable
    assert describe_brainflow_presets(board, live=True) == []
    with pytest.raises(DeviceNotIntegratedError):
        BrainFlowAdapter(info).connect()

    signals = eeg + int(ecg)
    block = np.zeros((signals + 3, rate))
    block[0] = np.arange(rate)
    block[signals + 1] = time.time() + np.arange(rate) / rate
    expected = [(-1) ** i * (i + 0.25) for i in range(1, signals + 1)]
    for row, voltage in enumerate(expected, start=1):
        block[row] = voltage
    path = tmp_path / "session.tsv"
    DataFilter.write_file(block, str(path), "w")
    frames: list[SignalFrame] = []
    reader = BrainFlowAdapter(info, playback=BrainFlowPlayback({0: path}))
    reader.connect()
    try:
        reader.start_stream(frames.append)
        deadline = time.monotonic() + 120
        while not frames and time.monotonic() < deadline:
            time.sleep(0.01)
    finally:
        reader.disconnect()
    assert frames
    for frame in frames:
        assert frame.source.simulated
        assert [c.measure_id for c in frame.channels] == (
            ["eeg.potential"] * eeg + ["ecg.potential"] * int(ecg) + ["event.marker"]
        )
        assert [c.unit_ucum for c in frame.channels] == ["uV"] * signals + ["1"]
        assert [row[0] for row in signal_frame_channels(frame)[:-1]] == expected
        notices = {
            q.code: q.channel_index for q in frame.quality if q.severity == QualitySeverity.WARNING
        }
        assert notices["sample_loss_unreported"] is None
        if ecg:
            assert notices["ecg_alignment_unverified"] == eeg
        else:
            assert "ecg_alignment_unverified" not in notices


def test_same_width_does_not_establish_device_identity() -> None:
    """Two eight-channel models share a width with the seven EEG plus ECG model."""
    octo = BoardShim.get_board_descr(59, 0)
    neo = BoardShim.get_board_descr(61, 0)
    assert octo["num_rows"] == neo["num_rows"] == BoardShim.get_board_descr(60, 0)["num_rows"]
    assert parse_brainflow_descriptor(0, neo, board_id=60) is None
    assert parse_brainflow_descriptor(0, octo, board_id=61) is None
    assert parse_brainflow_descriptor(1, neo, board_id=61) is None
    for change in (
        {"ecg_channels": [7]},
        {"sampling_rate": 500},
        {"timestamp_channel": 8},
        {"eeg_channels": list(range(7, 0, -1))},
    ):
        assert parse_brainflow_descriptor(0, {**octo, **change}, board_id=59) is None
