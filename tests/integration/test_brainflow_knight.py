# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — NeuroPawn Knight serial decoding
"""Verify the pinned Knight codecs on a pseudo-terminal without a physical device."""

from __future__ import annotations

import math
import os
import select
import struct
import time
from importlib.metadata import version
from queue import Queue

import numpy as np
import pytest
from brainflow.board_shim import BoardShim, BrainFlowInputParams

from fluctara.contracts.device_bench import EvidenceTier
from fluctara.contracts.frames import SignalFrame
from fluctara.devices.bench.session import record_brainflow_session
from fluctara.devices.catalog import DEVICE_CATALOG, DeviceType
from fluctara.devices.errors import STREAM_LOST_TRANSPORT_ERROR, BiometricChoiceRequiredError
from fluctara.devices.frames import signal_frame_channels, signal_frame_to_device_data
from fluctara.devices.neuro.brainflow_adapter import BrainFlowAdapter, parse_brainflow_descriptor
from fluctara.devices.neuro.brainflow_knight import knight_motion_quality
from fluctara.devices.orchestrator import DeviceOrchestrator
from fluctara.refusals import RequestRefusal

KNIGHTS = (DeviceType.NEUROPAWN_KNIGHT, DeviceType.NEUROPAWN_KNIGHT_IMU)


@pytest.mark.parametrize(("board_id", "rows", "width"), [(57, 13, 21), (66, 22, 57)])
def test_knight_pinned_serial_codec(board_id: int, rows: int, width: int) -> None:
    """Exercise the actual vendor decoder, command wire and signed EEG conversion."""
    assert version("brainflow") == "5.24.0"
    descr = BoardShim.get_board_descr(board_id, 0)
    assert descr["num_rows"] == rows
    assert descr["sampling_rate"] == 125
    assert descr["eeg_channels"] == list(range(1, 9))
    assert descr["other_channels"] == list(range(9, rows - 2))
    counts = [-32768, -31007, -256, -1, 0, 1, 511, 32767]
    motion = [0.25, -1.5, 9.8125, 0.125, -0.5, 0.0, 11.25, 0.0, -32.125]
    counters = [254, 255, 0, 1]
    packets = []
    for i, counter in enumerate(counters):
        payload = struct.pack(">BB8hBB", 0xA0, counter, *counts, 0x05, 0x82)
        if board_id == 66:
            payload += struct.pack("<9f", *(motion if i % 2 else [0.0] * 9))
        packet = payload + bytes([0xC0])
        assert len(packet) == width
        packets.append(packet)
    master, slave = os.openpty()
    try:
        params = BrainFlowInputParams()
        params.serial_port = os.ttyname(slave)
        board = BoardShim(board_id, params)
        board.prepare_session()
        try:
            board.start_stream()
            time.sleep(2.0)
            assert not select.select([master], [], [], 0)[0]
            board.config_board("chon_1_12")
            assert select.select([master], [], [], 1.0)[0]
            assert os.read(master, 64) == b"chon_1_12"
            stream = b"".join(packets)
            assert os.write(master, stream) == len(stream)
            deadline = time.monotonic() + 120
            while board.get_board_data_count() < len(counters) and time.monotonic() < deadline:
                time.sleep(0.01)
            data = board.get_board_data()
            assert data.shape == (rows, len(counters))
            np.testing.assert_array_equal(data[0], counters)
            expected = np.array(counts) * 4e6 / (32767 * 12 * 79.57)
            for i in range(len(counters)):
                np.testing.assert_allclose(data[1:9, i], expected, rtol=1e-9, atol=1e-10)
                np.testing.assert_array_equal(data[9:11, i], [5, 130])
                if board_id == 66:
                    np.testing.assert_array_equal(data[11:20, i], motion if i % 2 else [0.0] * 9)
            assert (data[-2] > 0).all()
            assert (data[-1] == 0).all()
        finally:
            board.release_session()
    finally:
        os.close(slave)
        os.close(master)


@pytest.mark.parametrize("device", KNIGHTS)
def test_knight_requires_consent_and_one_port(device: DeviceType) -> None:
    """Refuse an ambiguous target or missing grant before opening a serial session."""
    manager = DeviceOrchestrator(biometric_consent_checker=lambda owner: owner == "granted")
    for owner in (None, "refused"):
        with pytest.raises(BiometricChoiceRequiredError):
            manager.connect(device, owner=owner)
    with pytest.raises(BiometricChoiceRequiredError):
        DeviceOrchestrator().connect(device, owner="unknown")
    for port in (None, "  "):
        with pytest.raises(RequestRefusal, match="serial port"):
            manager.connect(device, owner="granted", serial_port=port)
    with pytest.raises(RequestRefusal, match="Bluetooth"):
        manager.connect(
            device, owner="granted", serial_port="COM8", mac_address="01:23:45:67:89:AB"
        )
    assert manager.status()["connections"] == {}
    with pytest.raises(ValueError, match="10 seconds"):
        record_brainflow_session(
            device,
            synthetic=False,
            tier=EvidenceTier.SIGNAL_PATH,
            capture_id="bench.knight.short",
            duration_s=10,
            unit_serial_sha256="sha256:" + "1" * 64,
            firmware_version="test",
            site_id="bench.test",
        )


def test_knight_missing_inertial_sample_keeps_the_original_block() -> None:
    """Keep aligned raw readings and EEG if one packet has no inertial data."""
    adapter = BrainFlowAdapter(DEVICE_CATALOG[DeviceType.NEUROPAWN_KNIGHT_IMU])
    (state,) = adapter.replay_streams()
    assert state.layout.row_indices == (*range(1, 9), *range(11, 20), 21)
    data = np.zeros((22, 2))
    data[1:9] = np.arange(1, 9)[:, None]
    data[11:20, 1] = [0, 0, 9.80665, 0, math.pi, 0, 0, 1, -3.25]
    data[20] = [100.0, 100.008]
    mixed = adapter.build_frame(state, data, 1_000_000_000)
    assert {q.channel_index for q in mixed.quality if q.code == "not_reported"} == set(range(8, 17))
    assert signal_frame_channels(mixed)[8:17] == data[11:20].tolist()
    view = signal_frame_to_device_data(mixed)
    assert view["eeg_channels"] == data[1:9].tolist()
    assert not {"accel_channels", "gyro_channels", "magnetometer_channels"}.intersection(view)
    data[20, 1] += 0.008
    valid = adapter.build_frame(state, data[:, 1:], 1_008_000_000)
    assert signal_frame_channels(valid)[8:17] == data[11:20, 1:].tolist()
    view = signal_frame_to_device_data(valid)
    assert view["accel_channels"] == [[0], [0], [1]]
    assert view["gyro_channels"] == [[0], [180], [0]]
    assert view["magnetometer_channels"] == [[0], [10], [-32.5]]


def test_knight_without_motion_sensors_gets_no_motion_note() -> None:
    """Leave a frame of the EEG board alone, which has none of the nine motion axes."""
    (state,) = BrainFlowAdapter(DEVICE_CATALOG[DeviceType.NEUROPAWN_KNIGHT]).replay_streams()
    descriptors = state.layout.channels
    assert not any(channel.measure_id.startswith("imu.") for channel in descriptors)
    assert knight_motion_quality(descriptors, [[0.0]] * len(descriptors)) == []


def test_knight_withdrawal_cancels_channel_activation() -> None:
    """Revoke during startup and observe that no second channel command follows."""
    master, slave = os.openpty()
    manager = DeviceOrchestrator(biometric_consent_checker=lambda owner: owner == "operator")
    try:
        manager.connect(
            DeviceType.NEUROPAWN_KNIGHT, owner="operator", serial_port=os.ttyname(slave)
        )
        assert select.select([master], [], [], 5)[0]
        assert os.read(master, 64) == b"chon_1_12"
        assert manager.forget_biometrics("operator") == 1
        assert not select.select([master], [], [], 1.1)[0]
        assert manager.latest_data(owner="operator") is None
    finally:
        manager.forget_biometrics("operator")
        os.close(slave)
        os.close(master)


def test_knight_imu_flushes_unconfigured_frames_before_delivery() -> None:
    """Exercise the eight input commands and both capture callbacks on the actual driver."""
    master, slave = os.openpty()
    adapter = BrainFlowAdapter(DEVICE_CATALOG[DeviceType.NEUROPAWN_KNIGHT_IMU])
    frames: Queue[SignalFrame] = Queue()
    chunks: Queue[list[float]] = Queue()
    try:
        adapter.connect(serial_port=os.ttyname(slave))
        adapter.start_stream(
            frames.put, on_chunk=lambda _, block, _ns: chunks.put(block[0].tolist())
        )
        payload = struct.pack(">8hBB", *range(1, 9), 1, 2) + struct.pack("<9f", *range(9)) + b"\xc0"
        for i in range(1, 9):
            assert select.select([master], [], [], 5)[0]
            assert os.read(master, 64) == f"chon_{i}_12".encode()
            assert os.write(master, bytes([0xA0, i]) + payload) == 57
        time.sleep(1.25)
        assert frames.empty() and chunks.empty()
        assert os.write(master, bytes([0xA0, 9]) + payload) == 57
        frame = frames.get(timeout=120)
        assert chunks.get(timeout=120) == [9]
        assert len(frame.channels) == 18
        assert signal_frame_channels(frame)[8:17] == [[value] for value in range(9)]
    finally:
        adapter.disconnect()
        os.close(slave)
        os.close(master)


def test_knight_changed_axis_order_is_refused() -> None:
    """Unknown firmware layouts must not turn electrode flags into acceleration."""
    descr = BoardShim.get_board_descr(66)
    descr["other_channels"] = [11, 10, 9, *range(12, 20)]
    with pytest.raises(RequestRefusal, match="row layout"):
        parse_brainflow_descriptor(0, descr, board_id=66)


def test_knight_disconnect_during_reset_writes_nothing() -> None:
    """A withdrawal before the first channel is enabled leaves the wire silent."""
    master, slave = os.openpty()
    adapter = BrainFlowAdapter(DEVICE_CATALOG[DeviceType.NEUROPAWN_KNIGHT])
    frames: Queue[SignalFrame] = Queue()
    try:
        adapter.connect(serial_port=os.ttyname(slave))
        adapter.start_stream(frames.put)
        adapter.stop_stream()
        assert not select.select([master], [], [], 0)[0]
        assert frames.empty()
    finally:
        adapter.disconnect()
        os.close(slave)
        os.close(master)


def test_knight_serial_loss_during_setup_ends_the_stream() -> None:
    """Unplug the virtual serial endpoint between the first and second commands."""
    master, slave = os.openpty()
    adapter = BrainFlowAdapter(DEVICE_CATALOG[DeviceType.NEUROPAWN_KNIGHT])
    frames: Queue[SignalFrame] = Queue()
    lost: Queue[str] = Queue()
    try:
        adapter.connect(serial_port=os.ttyname(slave))
        adapter.start_stream(frames.put, on_lost=lost.put)
        assert select.select([master], [], [], 5)[0]
        assert os.read(master, 64) == b"chon_1_12"
        os.close(master)
        master = -1
        assert lost.get(timeout=120) == STREAM_LOST_TRANSPORT_ERROR
        assert not adapter.is_connected
        assert frames.empty() and lost.empty()
    finally:
        adapter.disconnect()
        os.close(slave)
        if master >= 0:
            os.close(master)
