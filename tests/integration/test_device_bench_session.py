# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Device Bench Live Session Integration Tests
"""Record bench sessions on BrainFlow's synthetic board through the real adapter."""

from __future__ import annotations

import hashlib
import threading
import time
from collections.abc import Iterator
from typing import Any

import pytest
from brainflow.board_shim import BoardShim

from fluctara.contracts.device_bench import (
    CaptureAuthority,
    DeviceSessionCapture,
    EvidenceTier,
    LifecycleKind,
    PayloadEncoding,
)
from fluctara.contracts.frames import SignalFrame
from fluctara.devices.bench.replay import replay_brainflow_capture
from fluctara.devices.bench.session import (
    BRAINFLOW_ADAPTER_ID,
    SYNTHETIC_RUNTIME_ID,
    bench_device_info,
    record_brainflow_session,
)
from fluctara.devices.catalog import DeviceType
from fluctara.devices.neuro.brainflow_adapter import BrainFlowAdapter, FrameSink, LossSink

UNIT = "sha256:" + hashlib.sha256(b"session-integration-unit").hexdigest()


@pytest.fixture(autouse=True)
def _quiet_brainflow_sessions() -> Iterator[None]:
    BoardShim.disable_board_logger()
    yield
    BoardShim.release_all_sessions()


def _record(duration_s: float) -> DeviceSessionCapture:
    return record_brainflow_session(
        DeviceType.OPENBCI_CYTON,
        synthetic=True,
        tier=EvidenceTier.SIGNAL_PATH,
        capture_id="itest.session.0001",
        duration_s=duration_s,
        unit_serial_sha256=UNIT,
        firmware_version="v3.1.2",
        site_id="bench.integration-test",
    )


def test_a_synthetic_session_is_sealed_under_the_cyton_procedure_and_replays() -> None:
    """A synthetic session is sealed under the Cyton procedure and replays."""
    capture = _record(0.5)

    assert capture.authority is CaptureAuthority.SYNTHETIC_FIXTURE
    assert capture.target.runtime_id == SYNTHETIC_RUNTIME_ID
    assert capture.target.adapter_id == BRAINFLOW_ADAPTER_ID
    assert (capture.procedure_id, capture.procedure_version) == ("bench.eeg.cyton.test_signal", 1)
    assert capture.payload_encoding is PayloadEncoding.BRAINFLOW_ROWS_F64LE
    assert [event.event for event in capture.lifecycle] == [
        LifecycleKind.CONNECTED,
        LifecycleKind.DISCONNECTED,
    ]
    assert len(capture.packets) == len(capture.decoded_frame_sha256) > 0
    assert all(packet.device_counter is not None for packet in capture.packets)
    assert replay_brainflow_capture(capture, bench_device_info(capture)).matches


def test_a_board_lost_mid_session_ends_the_recording_with_one_disconnection(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A board lost mid session ends the recording with one disconnection."""
    start_stream = BrainFlowAdapter.start_stream

    def start_then_lose(
        self: BrainFlowAdapter,
        callback: FrameSink,
        on_lost: LossSink | None = None,
        **kwargs: Any,
    ) -> None:
        first = threading.Event()

        def deliver(frame: SignalFrame) -> None:
            callback(frame)
            first.set()

        start_stream(self, deliver, on_lost, **kwargs)
        assert first.wait(120.0)
        assert on_lost is not None
        on_lost("transport_error")

    monkeypatch.setattr(BrainFlowAdapter, "start_stream", start_then_lose)
    planned_s = 300.0
    began = time.monotonic()

    capture = _record(planned_s)

    # A recording that ignored the loss would last at least as long as planned.
    assert time.monotonic() - began < planned_s
    assert [event.event for event in capture.lifecycle] == [
        LifecycleKind.CONNECTED,
        LifecycleKind.DISCONNECTED,
    ]
    assert capture.packets
