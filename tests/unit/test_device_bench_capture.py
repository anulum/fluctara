# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Device Bench Capture Recorder Tests
"""Recorder tests: relative host times, sealing, frame digests and the BrainFlow hook."""

from __future__ import annotations

import hashlib
import math

import numpy as np
import pytest
from pydantic import ValidationError

from fluctara.contracts.device_bench import (
    BenchTarget,
    CaptureAuthority,
    DeviceSessionCapture,
    EvidenceTier,
    LifecycleKind,
    PayloadEncoding,
)
from fluctara.devices.bench.capture import CaptureRecorder, brainflow_chunk_sink
from fluctara.devices.bench.replay import decoded_content_digest
from fluctara.devices.frames import SignalChannel, SignalFrameFactory

TARGET = BenchTarget(
    device_type="openbci_cyton",
    transport="brainflow_local",
    adapter_id="fluctara.brainflow",
    adapter_version="9be8ffe1",
    unit_serial_sha256="sha256:" + hashlib.sha256(b"unit-test-unit").hexdigest(),
    firmware_version="v3.1.2",
    host_os="linux",
    host_os_version="6.8.0",
    runtime_id="brainflow",
    runtime_version="5.23.0",
    application_version="0.3.0",
    site_id="bench.unit-test",
)


def _seal(recorder: CaptureRecorder) -> DeviceSessionCapture:
    return recorder.seal(
        capture_id="unit.capture.0001",
        target=TARGET,
        tier=EvidenceTier.SIGNAL_PATH,
        authority=CaptureAuthority.SYNTHETIC_FIXTURE,
        procedure_id="bench.unit.test",
        procedure_version=1,
        started_at_utc_us=1_796_334_000_000_000,
    )


def test_packets_and_lifecycle_are_timed_from_the_capture_start() -> None:
    """Packets and lifecycle are timed from the capture start."""
    recorder = CaptureRecorder(payload_encoding=PayloadEncoding.TRANSPORT_BYTES, start_ns=1_000)
    recorder.add_lifecycle(LifecycleKind.CONNECTED, arrival_ns=1_000)
    recorder.add_packet(channel="serial", payload=b"\x01\x02", arrival_ns=1_500, device_counter=7)
    recorder.add_packet(channel="serial", payload=b"\x03", arrival_ns=2_250)
    recorder.add_lifecycle(LifecycleKind.DISCONNECTED, arrival_ns=3_000)
    capture = _seal(recorder)
    assert [packet.host_receive_ns for packet in capture.packets] == [500, 1_250]
    assert [packet.index for packet in capture.packets] == [0, 1]
    assert [packet.payload() for packet in capture.packets] == [b"\x01\x02", b"\x03"]
    assert capture.packets[0].device_counter == 7
    assert capture.packets[1].device_counter is None
    assert [(event.event, event.host_receive_ns) for event in capture.lifecycle] == [
        (LifecycleKind.CONNECTED, 0),
        (LifecycleKind.DISCONNECTED, 2_000),
    ]


def test_an_arrival_before_the_capture_start_is_refused() -> None:
    """An arrival before the capture start is refused."""
    recorder = CaptureRecorder(payload_encoding=PayloadEncoding.TRANSPORT_BYTES, start_ns=1_000)
    with pytest.raises(ValueError, match="before the capture started"):
        recorder.add_packet(channel="serial", payload=b"\x00", arrival_ns=999)
    with pytest.raises(ValueError, match="before the capture started"):
        recorder.add_lifecycle(LifecycleKind.CONNECTED, arrival_ns=999)


def test_frames_are_recorded_by_decoded_content_digest_in_order() -> None:
    """Frames are recorded by decoded content digest in order."""
    factory = SignalFrameFactory(
        stream_id="brainflow:openbci_cyton",
        source_id="brainflow:openbci_cyton",
        source_kind="brainflow.eeg",
        channels=[
            SignalChannel(channel_id="eeg.channel.1", measure_id="eeg.potential", unit_ucum="uV")
        ],
        sample_rate_hz=250,
        epoch_id="unit-session",
        simulated=False,
    )
    first = factory.build([[1.0, 2.0]], ticks=10, sequence=1)
    second = factory.build([[3.0, 4.0]], ticks=20, sequence=2)
    recorder = CaptureRecorder(payload_encoding=PayloadEncoding.TRANSPORT_BYTES, start_ns=0)
    recorder.add_packet(channel="serial", payload=b"\x00", arrival_ns=10)
    recorder.add_frame(first)
    recorder.add_frame(second)
    capture = _seal(recorder)
    assert capture.decoded_frame_sha256 == (
        decoded_content_digest(first),
        decoded_content_digest(second),
    )


def test_sealing_an_empty_recording_fails_closed() -> None:
    """Sealing an empty recording fails closed."""
    recorder = CaptureRecorder(payload_encoding=PayloadEncoding.TRANSPORT_BYTES, start_ns=0)
    with pytest.raises(ValidationError, match="at least one packet"):
        _seal(recorder)


def test_brainflow_sink_records_the_block_bytes_and_the_package_counter() -> None:
    """BrainFlow sink records the block bytes and the package counter."""
    recorder = CaptureRecorder(payload_encoding=PayloadEncoding.BRAINFLOW_ROWS_F64LE, start_ns=0)
    sink = brainflow_chunk_sink(recorder, counter_row=0)
    # 3 rows x 2 samples; row 0 is the package counter (5, 6).
    block = np.array([[5.0, 6.0], [0.25, -0.5], [7.0, 8.0]])
    sink("default", block, 40)
    capture = _seal(recorder)
    packet = capture.packets[0]
    assert packet.channel == "brainflow:default"
    assert packet.host_receive_ns == 40
    assert packet.device_counter == 5
    # Row-major little-endian float64: 5.0, 6.0, 0.25, -0.5, 7.0, 8.0.
    assert packet.payload() == np.array([5.0, 6.0, 0.25, -0.5, 7.0, 8.0], dtype="<f8").tobytes()


def test_brainflow_sink_without_a_usable_counter_records_none() -> None:
    """BrainFlow sink without a usable counter records none."""
    recorder = CaptureRecorder(payload_encoding=PayloadEncoding.BRAINFLOW_ROWS_F64LE, start_ns=0)
    brainflow_chunk_sink(recorder, counter_row=None)("default", np.zeros((2, 1)), 1)
    brainflow_chunk_sink(recorder, counter_row=0)("default", np.array([[math.nan], [1.0]]), 2)
    brainflow_chunk_sink(recorder, counter_row=5)("default", np.zeros((2, 1)), 3)
    capture = _seal(recorder)
    assert [packet.device_counter for packet in capture.packets] == [None, None, None]
