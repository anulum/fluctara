# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Test Device Stream Loss
"""A device stream that dies ends the loop instead of freezing it.

BrainFlow's synthetic board and a real in-process Lab Streaming Layer outlet stand in for
hardware. Releasing every BrainFlow session underneath a streaming adapter, deleting an
LSL outlet, and an LSL outlet that stops pushing are real transport failures: each must
mark the adapter disconnected, report the loss once, and, through the orchestrator, drop
the connection and its latest sample, unplug the stream from the closed-loop coordinator
and record the loss for its owner only.
"""

from __future__ import annotations

import math
import threading
import time
import uuid
from collections.abc import Callable, Iterator

import pylsl
import pytest
from brainflow.board_shim import BoardIds, BoardShim, BrainFlowError

from fluctara.closedloop.coordinator import ClosedLoopCoordinator
from fluctara.contracts.frames import SignalFrame
from fluctara.devices.catalog import (
    DeviceCategory,
    DeviceInfo,
    DevicePath,
    DeviceTransport,
    DeviceType,
    IntegrationStatus,
)
from fluctara.devices.errors import STREAM_LOST_STALLED, STREAM_LOST_TRANSPORT_ERROR
from fluctara.devices.neuro.brainflow_adapter import BrainFlowAdapter, FrameSink, LossSink
from fluctara.devices.neuro.lsl_adapter import LslAdapter
from fluctara.devices.orchestrator import DeviceOrchestrator

SYNTHETIC_BOARD = BoardIds.SYNTHETIC_BOARD.value
WAIT_S = 120.0
#: ``pylsl.resolve_streams`` always waits its whole timeout, so keep it short.
RESOLVE_S = 2.0


def _synthetic_board_device() -> DeviceInfo:
    """A catalogue entry whose local BrainFlow path opens BrainFlow's synthetic board."""
    return DeviceInfo(
        device_type=DeviceType.OPENBCI_CYTON,
        category=DeviceCategory.EEG,
        board_id=SYNTHETIC_BOARD,
        eeg_channels=tuple(BoardShim.get_eeg_channels(SYNTHETIC_BOARD)[:4]),
        sample_rate=BoardShim.get_sampling_rate(SYNTHETIC_BOARD),
        display_name="BrainFlow synthetic board",
        paths=(
            DevicePath(
                DeviceTransport.BRAINFLOW_LOCAL,
                IntegrationStatus.ADAPTER_IMPLEMENTED_UNQUALIFIED,
                "In-process synthetic board for tests.",
            ),
        ),
    )


def _eventually(condition: Callable[[], bool]) -> bool:
    """Poll ``condition`` until it holds or :data:`WAIT_S` passes."""
    deadline = time.monotonic() + WAIT_S
    while time.monotonic() < deadline:
        if condition():
            return True
        time.sleep(0.05)
    return condition()


@pytest.fixture(autouse=True)
def _quiet_brainflow() -> Iterator[None]:
    """Keep BrainFlow's native logger out of the test output; release every session after."""
    BoardShim.disable_board_logger()
    yield
    BoardShim.release_all_sessions()


class _Losses:
    """Collect loss reasons reported by an adapter and signal the first."""

    def __init__(self) -> None:
        self.reasons: list[str] = []
        self.reported = threading.Event()

    def __call__(self, reason: str) -> None:
        self.reasons.append(reason)
        self.reported.set()


def test_a_released_board_ends_the_stream_once_and_disconnects() -> None:
    """Releasing the board under a streaming adapter is one reported transport loss."""
    adapter = BrainFlowAdapter(_synthetic_board_device())
    adapter.connect()
    frames = threading.Event()
    losses = _Losses()
    adapter.start_stream(lambda _frame: frames.set(), on_lost=losses)
    try:
        assert frames.wait(WAIT_S)
        BoardShim.release_all_sessions()
        assert losses.reported.wait(WAIT_S)
        time.sleep(0.3)  # one more poll interval: the loss must not be reported again
    finally:
        adapter.disconnect()
    assert losses.reasons == [STREAM_LOST_TRANSPORT_ERROR]
    assert adapter.lost_reason == STREAM_LOST_TRANSPORT_ERROR
    assert (adapter.is_connected, adapter.is_streaming) == (False, False)


def test_a_loss_without_a_listener_is_still_recorded() -> None:
    """With no ``on_lost``, the adapter still ends the stream and records the reason."""
    adapter = BrainFlowAdapter(_synthetic_board_device())
    adapter.connect()
    frames = threading.Event()
    adapter.start_stream(lambda _frame: frames.set())
    assert frames.wait(WAIT_S)
    BoardShim.release_all_sessions()
    assert _eventually(lambda: not adapter.is_connected)
    assert adapter.lost_reason == STREAM_LOST_TRANSPORT_ERROR
    adapter.disconnect()
    assert not adapter.is_streaming


def test_a_reconnect_after_a_loss_is_explicit_and_clears_the_reason() -> None:
    """A lost adapter streams again only after :meth:`connect`, which clears the reason."""
    adapter = BrainFlowAdapter(_synthetic_board_device())
    adapter.connect()
    losses = _Losses()
    adapter.start_stream(lambda _frame: None, on_lost=losses)
    BoardShim.release_all_sessions()
    assert losses.reported.wait(WAIT_S)
    adapter.disconnect()
    adapter.connect()
    assert adapter.lost_reason is None
    assert adapter.is_connected
    adapter.disconnect()


@pytest.mark.parametrize("with_coordinator", [True, False])
def test_the_orchestrator_drops_a_lost_board_and_records_it_for_its_owner(
    with_coordinator: bool,
) -> None:
    """The lost device leaves the owner's status, its sample is forgotten, the loss is recorded."""
    orchestrator = DeviceOrchestrator(catalog={DeviceType.OPENBCI_CYTON: _synthetic_board_device()})
    coordinator = ClosedLoopCoordinator()
    if with_coordinator:
        orchestrator.set_coordinator(coordinator)
    device_id = orchestrator.connect(DeviceType.OPENBCI_CYTON, owner="owner-a")["device_id"]
    assert _eventually(lambda: orchestrator.latest_data(owner="owner-a") is not None)
    if with_coordinator:
        assert _eventually(lambda: coordinator.sensor_bus_summary()["active_stream_count"] == 1)

    BoardShim.release_all_sessions()
    assert _eventually(lambda: orchestrator.lost_devices(owner="owner-a") != [])

    assert orchestrator.status(owner="owner-a") == {"connections": {}}
    assert orchestrator.latest_data(owner="owner-a") is None
    assert orchestrator.latest_data() is None
    (loss,) = orchestrator.lost_devices(owner="owner-a")
    assert (loss["device_id"], loss["device_type"], loss["reason"]) == (
        device_id,
        DeviceType.OPENBCI_CYTON.value,
        STREAM_LOST_TRANSPORT_ERROR,
    )
    assert "owner" not in loss
    assert orchestrator.lost_devices(owner="owner-b") == []
    assert orchestrator.lost_devices() == [loss]
    if with_coordinator:
        assert coordinator.sensor_bus_summary()["active_stream_count"] == 0
    with pytest.raises(KeyError):
        orchestrator.disconnect(device_id, owner="owner-a")


def test_a_board_lost_on_its_first_poll_is_dropped_before_connect_returns(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A loss reported before ``connect`` returns still drops, unplugs and records the device.

    The board is released as soon as its stream starts, and ``connect`` goes on only after
    the orchestrator has handled the loss, so the loss always precedes the return.
    """
    start_stream = BrainFlowAdapter.start_stream

    def start_then_lose(
        adapter: BrainFlowAdapter, callback: FrameSink, on_lost: LossSink | None = None
    ) -> None:
        handled = threading.Event()

        def report(reason: str) -> None:
            assert on_lost is not None
            on_lost(reason)
            handled.set()

        start_stream(adapter, callback, on_lost=report)
        BoardShim.release_all_sessions()
        assert handled.wait(WAIT_S)

    monkeypatch.setattr(BrainFlowAdapter, "start_stream", start_then_lose)
    orchestrator = DeviceOrchestrator(catalog={DeviceType.OPENBCI_CYTON: _synthetic_board_device()})
    device_id = orchestrator.connect(DeviceType.OPENBCI_CYTON, owner="owner-a")["device_id"]

    assert orchestrator.status() == {"connections": {}}
    (loss,) = orchestrator.lost_devices(owner="owner-a")
    assert (loss["device_id"], loss["reason"]) == (device_id, STREAM_LOST_TRANSPORT_ERROR)


def test_a_board_whose_stream_fails_to_start_is_released_and_not_kept(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A transport failure as the stream starts leaves no connection behind; connect raises."""
    start_stream = BrainFlowAdapter.start_stream
    adapters: list[BrainFlowAdapter] = []

    def release_then_start(
        adapter: BrainFlowAdapter, callback: FrameSink, on_lost: LossSink | None = None
    ) -> None:
        adapters.append(adapter)
        BoardShim.release_all_sessions()
        start_stream(adapter, callback, on_lost=on_lost)

    monkeypatch.setattr(BrainFlowAdapter, "start_stream", release_then_start)
    orchestrator = DeviceOrchestrator(catalog={DeviceType.OPENBCI_CYTON: _synthetic_board_device()})
    with pytest.raises(BrainFlowError):
        orchestrator.connect(DeviceType.OPENBCI_CYTON, owner="owner-a")

    assert orchestrator.status() == {"connections": {}}
    assert orchestrator.lost_devices() == []
    (adapter,) = adapters
    assert (adapter.is_connected, adapter.is_streaming) == (False, False)
    assert adapter.lost_reason == STREAM_LOST_TRANSPORT_ERROR


def _lsl_outlet(rate_hz: float) -> tuple[pylsl.StreamOutlet, str]:
    """Open a two-channel EEG outlet with a unique name; return it and the name."""
    name = f"loss-{uuid.uuid4().hex[:10]}"
    info = pylsl.StreamInfo(name, "EEG", 2, rate_hz, "float32", f"{name}-source")
    return pylsl.StreamOutlet(info), name


def _stream_until_a_frame(adapter: LslAdapter, outlet: pylsl.StreamOutlet, losses: _Losses) -> None:
    """Start streaming and push samples until the adapter has delivered a frame."""
    frames = threading.Event()

    def on_frame(_frame: SignalFrame) -> None:
        frames.set()

    adapter.start_stream(on_frame, on_lost=losses)
    deadline = time.monotonic() + WAIT_S
    while not frames.is_set() and time.monotonic() < deadline:
        outlet.push_chunk([[1.0, 2.0]] * 10)
        time.sleep(0.05)
    assert frames.is_set()


def test_a_vanished_lsl_source_ends_the_stream_once() -> None:
    """Deleting the outlet is one reported transport loss; the inlet does not wait it out."""
    outlet, name = _lsl_outlet(100.0)
    adapter = LslAdapter(stream_type="EEG", name=name, resolve_timeout=RESOLVE_S)
    adapter.connect()
    losses = _Losses()
    _stream_until_a_frame(adapter, outlet, losses)
    del outlet
    try:
        assert losses.reported.wait(WAIT_S)
        time.sleep(0.3)
    finally:
        adapter.disconnect()
    assert losses.reasons == [STREAM_LOST_TRANSPORT_ERROR]
    assert (adapter.is_connected, adapter.lost_reason) == (False, STREAM_LOST_TRANSPORT_ERROR)


def test_a_silent_regular_rate_lsl_source_is_lost_as_stalled() -> None:
    """An outlet that stays open but stops pushing is lost once its stall bound passes."""
    outlet, name = _lsl_outlet(100.0)
    adapter = LslAdapter(stream_type="EEG", name=name, resolve_timeout=RESOLVE_S, stall_timeout=0.5)
    adapter.connect()
    losses = _Losses()
    _stream_until_a_frame(adapter, outlet, losses)
    try:
        assert losses.reported.wait(WAIT_S)
    finally:
        adapter.disconnect()
    assert losses.reasons == [STREAM_LOST_STALLED]
    assert not adapter.is_connected
    del outlet


def test_an_lsl_loss_without_a_listener_is_still_recorded() -> None:
    """With no ``on_lost``, a stalled stream still ends and records its reason."""
    outlet, name = _lsl_outlet(100.0)
    adapter = LslAdapter(stream_type="EEG", name=name, resolve_timeout=RESOLVE_S, stall_timeout=0.3)
    adapter.connect()
    frames = threading.Event()
    adapter.start_stream(lambda _frame: frames.set())
    deadline = time.monotonic() + WAIT_S
    while not frames.is_set() and time.monotonic() < deadline:
        outlet.push_chunk([[1.0, 2.0]] * 10)
        time.sleep(0.05)
    assert frames.is_set()
    assert _eventually(lambda: not adapter.is_connected)
    assert adapter.lost_reason == STREAM_LOST_STALLED
    adapter.disconnect()
    del outlet


def test_an_lsl_loss_handler_may_disconnect_from_the_polling_thread() -> None:
    """``on_lost`` runs on the polling thread; disconnecting there neither blocks nor fails."""
    outlet, name = _lsl_outlet(100.0)
    adapter = LslAdapter(stream_type="EEG", name=name, resolve_timeout=RESOLVE_S, stall_timeout=0.3)
    adapter.connect()
    losses = _Losses()

    def disconnect_on_loss(reason: str) -> None:
        adapter.disconnect()
        losses(reason)

    frames = threading.Event()
    adapter.start_stream(lambda _frame: frames.set(), on_lost=disconnect_on_loss)
    deadline = time.monotonic() + WAIT_S
    while not frames.is_set() and time.monotonic() < deadline:
        outlet.push_chunk([[1.0, 2.0]] * 10)
        time.sleep(0.05)
    assert frames.is_set()
    assert losses.reported.wait(WAIT_S)
    assert losses.reasons == [STREAM_LOST_STALLED]
    assert (adapter.is_connected, adapter.is_streaming) == (False, False)
    del outlet


def test_an_irregular_rate_lsl_source_is_refused_at_connect() -> None:
    """A stream without a nominal rate cannot become canonical frames, so connect refuses it."""
    outlet, name = _lsl_outlet(pylsl.IRREGULAR_RATE)
    adapter = LslAdapter(stream_type="EEG", name=name, resolve_timeout=RESOLVE_S)
    with pytest.raises(RuntimeError, match="no nominal sample rate"):
        adapter.connect()
    assert not adapter.is_connected
    del outlet


@pytest.mark.parametrize("stall_timeout", [0.0, -1.0, math.inf, math.nan])
def test_the_stall_bound_must_be_positive_and_finite(stall_timeout: float) -> None:
    """A stall bound that is not positive and finite is refused at construction.

    An infinite bound would never pass, so a silent stream would never be lost.
    """
    with pytest.raises(ValueError, match="stall_timeout"):
        LslAdapter(stall_timeout=stall_timeout)
