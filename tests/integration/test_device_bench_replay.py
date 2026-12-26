# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Device Bench Record-and-Replay Integration Tests
"""Record a live BrainFlow session through the real adapter, then replay it.

BrainFlow's in-process synthetic board stands in for hardware, so the capture is
labelled ``synthetic_fixture``; the record, the adapter frame path and the
replay are the production ones.
"""

from __future__ import annotations

import base64
import hashlib
import json
import struct
import time
from collections.abc import Iterator
from typing import Any

import pytest
from brainflow.board_shim import BoardIds, BoardShim

from fluctara.contracts.device_bench import (
    ZERO_DIGEST,
    BenchTarget,
    CaptureAuthority,
    DeviceSessionCapture,
    EvidenceTier,
    LifecycleKind,
    PayloadEncoding,
)
from fluctara.contracts.frames import SignalFrame
from fluctara.devices.bench.capture import CaptureRecorder, brainflow_chunk_sink
from fluctara.devices.bench.replay import replay_brainflow_capture, replay_conformance_receipt
from fluctara.devices.catalog import (
    DeviceCategory,
    DeviceInfo,
    DevicePath,
    DeviceTransport,
    DeviceType,
    IntegrationStatus,
)
from fluctara.devices.neuro.brainflow_adapter import BrainFlowAdapter

SYNTHETIC_BOARD = BoardIds.SYNTHETIC_BOARD.value
WAIT_S = 120.0
MIN_FRAMES = 6


def _synthetic_device() -> DeviceInfo:
    return DeviceInfo(
        device_type=DeviceType.OPENBCI_CYTON,
        category=DeviceCategory.EEG,
        board_id=SYNTHETIC_BOARD,
        eeg_channels=tuple(BoardShim.get_eeg_channels(SYNTHETIC_BOARD)),
        sample_rate=BoardShim.get_sampling_rate(SYNTHETIC_BOARD),
        display_name="BrainFlow synthetic board for bench record and replay",
        paths=(
            DevicePath(
                DeviceTransport.BRAINFLOW_LOCAL,
                IntegrationStatus.ADAPTER_IMPLEMENTED_UNQUALIFIED,
                "In-process BrainFlow synthetic board.",
            ),
        ),
    )


@pytest.fixture(autouse=True)
def _quiet_brainflow_sessions() -> Iterator[None]:
    BoardShim.disable_board_logger()
    yield
    BoardShim.release_all_sessions()


def _record(info: DeviceInfo) -> tuple[DeviceSessionCapture, list[SignalFrame]]:
    adapter = BrainFlowAdapter(info, poll_interval_s=0.02)
    recorder = CaptureRecorder(
        payload_encoding=PayloadEncoding.BRAINFLOW_ROWS_F64LE, start_ns=time.monotonic_ns()
    )
    frames: list[SignalFrame] = []

    def on_frame(frame: SignalFrame) -> None:
        frames.append(frame)
        recorder.add_frame(frame)

    adapter.connect()
    recorder.add_lifecycle(LifecycleKind.CONNECTED, arrival_ns=time.monotonic_ns())
    adapter.start_stream(
        on_frame,
        on_chunk=brainflow_chunk_sink(
            recorder, counter_row=BoardShim.get_package_num_channel(SYNTHETIC_BOARD)
        ),
    )
    deadline = time.monotonic() + WAIT_S
    while len(frames) < MIN_FRAMES and time.monotonic() < deadline:
        time.sleep(0.01)
    adapter.disconnect()
    recorder.add_lifecycle(LifecycleKind.DISCONNECTED, arrival_ns=time.monotonic_ns())
    capture = recorder.seal(
        capture_id="itest.synthetic.0001",
        target=BenchTarget(
            device_type="openbci_cyton",
            transport="brainflow_local",
            adapter_id="fluctara.brainflow",
            adapter_version="itest",
            unit_serial_sha256="sha256:" + hashlib.sha256(b"brainflow-synthetic").hexdigest(),
            firmware_version="synthetic",
            host_os="linux",
            host_os_version="itest",
            runtime_id="brainflow.synthetic_board",
            runtime_version="5.23",
            application_version="itest",
            site_id="bench.integration-test",
        ),
        tier=EvidenceTier.SIGNAL_PATH,
        authority=CaptureAuthority.SYNTHETIC_FIXTURE,
        procedure_id="bench.replay.integration",
        procedure_version=1,
        started_at_utc_us=time.time_ns() // 1_000,
    )
    return capture, frames


def _resealed(payload: dict[str, Any]) -> DeviceSessionCapture:
    payload["capture_sha256"] = ZERO_DIGEST
    canonical = json.dumps(payload, sort_keys=True, separators=(",", ":"), ensure_ascii=False)
    payload["capture_sha256"] = "sha256:" + hashlib.sha256(canonical.encode()).hexdigest()
    return DeviceSessionCapture.model_validate(payload)


def test_a_recorded_live_session_replays_with_identical_decoded_content() -> None:
    """A recorded live session replays with identical decoded content."""
    info = _synthetic_device()
    capture, frames = _record(info)
    assert len(frames) >= MIN_FRAMES
    assert len(capture.packets) == len(frames) == len(capture.decoded_frame_sha256)
    assert [event.event for event in capture.lifecycle] == [
        LifecycleKind.CONNECTED,
        LifecycleKind.DISCONNECTED,
    ]

    result = replay_brainflow_capture(capture, info)

    assert result.matches, result.mismatched_indices
    assert len(result.frames) == len(frames)
    assert all(frame.source.simulated for frame in frames)
    assert all(frame.source.simulated for frame in result.frames)
    assert [frame.frame_id for frame in result.frames] == [frame.frame_id for frame in frames]

    receipt = replay_conformance_receipt(capture, result)
    assert receipt.passed, [item.detail for item in receipt.findings if not item.passed]


def test_one_tampered_sample_is_found_at_its_frame() -> None:
    """One tampered sample is found at its frame."""
    info = _synthetic_device()
    capture, _ = _record(info)
    payload = capture.model_dump(mode="json", by_alias=True)
    raw = bytearray(capture.packets[1].payload())
    # Rows are stored row-major: the first sample of the first EEG row sits at
    # eeg_row * samples_in_block * 8 bytes. Change that one decoded value by 1 uV.
    samples_in_block = len(raw) // 8 // BoardShim.get_num_rows(SYNTHETIC_BOARD)
    offset = BoardShim.get_eeg_channels(SYNTHETIC_BOARD)[0] * samples_in_block * 8
    (value,) = struct.unpack_from("<d", raw, offset)
    struct.pack_into("<d", raw, offset, value + 1.0)
    payload["packets"][1]["payload_b64"] = base64.b64encode(bytes(raw)).decode()

    result = replay_brainflow_capture(_resealed(payload), info)

    assert result.mismatched_indices == (1,)
